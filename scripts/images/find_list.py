#!/usr/bin/env python
"""Uploaded product lists, for the app's "Find an image" screen
(web/app/images/find).

    python scripts/images/find_list.py parse <list_id> --file-name order.xlsx
    python scripts/images/find_list.py work     # find images for everything queued

Each list is a folder, work/find_lists/<list_id>/:

    upload.csv | .xlsx   the file as uploaded
    list.json            the products read and the rows left out; never changes
    row-<n>.json         one product's place in the queue, once it has one:
                         queued -> running -> finished, and the run that found
                         its photo. The app adds the person's decision.

`work` holds a lock, so however many lists are waiting, one worker takes them in
the order they were queued. It stops when nothing is left, or when a service
account is out of credit, in which case the rest stay queued. Products it was
halfway through when a computer went down are simply done again.
"""
from __future__ import annotations

import argparse
import csv
import fcntl
import json
import os
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
LISTS_DIR = BASE / "work" / "find_lists"
WORKERS = 4
POLL_SECONDS = 1.0
HEADER_SEARCH_ROWS = 10

COLUMNS = {
    "name": {"description", "product description", "item description", "product", "product name", "name", "item name"},
    "id": {"item number", "item no", "item", "item id", "id", "sku", "product id"},
    "pack": {"pack", "pack count", "case pack"},
    "size": {"size / uom", "size/uom", "size", "unit size", "uom"},
}


class ListError(Exception):
    """A problem with the file, worded for the person who uploaded it."""


def _text(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def read_cells(path: Path) -> list[list[str]]:
    if path.suffix == ".xlsx":
        from openpyxl import load_workbook

        try:
            sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
            return [[_text(c) for c in row] for row in sheet.iter_rows(values_only=True)]
        except Exception as exc:
            raise ListError("This Excel file could not be opened. Save it again as .xlsx or .csv.") from exc
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # Excel's "CSV" on Windows
    return [[_text(c) for c in row] for row in csv.reader(text.splitlines())]


def find_columns(cells: list[list[str]]) -> tuple[int, dict[str, int]]:
    """(index of the first product row, {field: column})."""
    for i, row in enumerate(cells[:HEADER_SEARCH_ROWS]):
        labels = [c.lower().rstrip("#:. ") for c in row]
        found = {f: next(j for j, c in enumerate(labels) if c in names)
                 for f, names in COLUMNS.items() if any(c in names for c in labels)}
        if "name" in found:
            return i + 1, found
    if cells and max(len([c for c in row if c]) for row in cells) == 1:
        return 0, {"name": next(j for row in cells for j, c in enumerate(row) if c)}
    first = ", ".join(c for c in next((r for r in cells if any(r)), []) if c)[:120]
    raise ListError(f'No "Description" column was found. The first row reads: {first or "nothing"}.')


def parse(path: Path) -> dict:
    cells = read_cells(path)
    start, cols = find_columns(cells)
    rows, skipped, seen = [], [], set()
    for number, row in enumerate(cells[start:], start + 1):
        rec = {f: row[j] if j < len(row) else "" for f, j in cols.items()}
        name, item = rec["name"][:200], rec.get("id", "")
        if not any(row):
            continue
        key = item.lower() or name.lower()
        why = ("no description" if not name
               else "not a product description" if len(re.findall(r"[A-Za-z]", name)) < 3
               else "repeats an earlier row" if key in seen else "")
        if why:
            skipped.append({"row": number, "text": name or item, "why": why})
            continue
        seen.add(key)
        pack = rec.get("pack", "")
        rows.append({"row": number, "id": item, "name": name, "size": rec.get("size", "")[:40],
                     "pack": pack if re.fullmatch(r"[1-9]\d{0,3}", pack) else ""})
    if not rows:
        raise ListError("No products were found in this file.")
    return {"rows": rows, "skipped": skipped}


def save(path: Path, data: dict) -> None:
    """Written whole, then swapped in, so the app never reads half a file."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def entries(state: str) -> list[tuple[Path, dict]]:
    """Every product in this state, in all lists, oldest first."""
    found = [(p, json.loads(p.read_text())) for p in LISTS_DIR.glob("*/row-*.json")]
    return sorted(((p, e) for p, e in found if e["state"] == state),
                  key=lambda x: (x[1]["queued_at"], x[1]["row"]))


# A service refusing us for lack of credit or quota says nothing about the
# product, and the next one would be refused too.
OUT_OF_CREDIT = re.compile(r"RESOURCE_EXHAUSTED|PAYMENT REQUIRED|\b402\b|credits? (are )?depleted|not enough credits",
                           re.IGNORECASE)
CREDIT_MESSAGE = "An image service account is out of credit or over its limit. Top it up, then carry on."


def do_one(path: Path, entry: dict) -> bool:
    """True when done; False when the account ran out, leaving the product queued."""
    import find_image

    entry = {**entry, "state": "running", "run_id": f"find-{secrets.token_hex(4)}"}
    save(path, entry)
    try:
        find_image.run(entry["run_id"], entry["name"], entry["pack"], entry["size"])
    except Exception as exc:  # already in that product's status; the rest carry on
        print(f"{entry['name']}: {exc!r}", flush=True)
    status = json.loads((find_image.RUNS_DIR / entry["run_id"] / "status.json").read_text())
    if status["status"] == "error" and OUT_OF_CREDIT.search(status.get("reason", "")):
        entry.pop("run_id")
        save(path, {**entry, "state": "queued"})
        return False
    save(path, {**entry, "state": "finished"})
    return True


def work() -> None:
    LISTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(LISTS_DIR / "worker.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # waits its turn; released even by a crash
        save(LISTS_DIR / "worker.json", {"pid": os.getpid()})
        for path, entry in entries("running"):  # left behind by a worker that died
            save(path, {**entry, "state": "queued"})
        with ThreadPoolExecutor(WORKERS) as pool:
            busy: dict = {}
            stop = False
            while True:
                stop = stop or any(f.done() and not f.result() for f in busy)
                busy = {f: p for f, p in busy.items() if not f.done()}
                waiting = [] if stop else [x for x in entries("queued") if x[0] not in busy.values()]
                if not waiting and not busy:
                    if stop:
                        save(LISTS_DIR / "worker.json", {"pid": 0, "why": CREDIT_MESSAGE})
                    return
                for path, entry in waiting[:WORKERS - len(busy)]:
                    busy[pool.submit(do_one, path, entry)] = path
                time.sleep(POLL_SECONDS)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=["parse", "work"])
    ap.add_argument("list_id", nargs="?")
    ap.add_argument("--file-name", default="")
    args = ap.parse_args()
    if args.action == "work":
        return work()
    folder = LISTS_DIR / args.list_id
    try:
        data = parse(next(folder.glob("upload.*")))
    except ListError as exc:
        data = {"error": str(exc)}
    save(folder / "list.json", {"file": args.file_name, "created": time.time(), **data})


if __name__ == "__main__":
    main()
