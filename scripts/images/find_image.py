#!/usr/bin/env python
"""Find one product image from a typed description, for the app's
"Find an image" screen (web/app/images/find).

    python scripts/images/find_image.py <run_id> --name "GATORADE 20OZ COOL BLUE" [--pack 24] [--size "20 OZ"]

Runs the same pipeline as the catalogue: search, screen, judge, re-check,
confirm, then the logo. Everything stays in work/find_runs/<run_id>/, so a
one-off search never touches the catalogue's own images:

    status.json   progress, then the result; polled by the app
    image.jpg     the watermarked image, only when one was found
    photo.json    the full record, including where the photo came from; the
                  screen does not show that, but the record is kept
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from PIL import Image

from imagesourcing import config, flags
from imagesourcing.grid_pipeline import process_product_grid
from imagesourcing.phase1.process import MIN_PRODUCT_FILL, product_fill
from imagesourcing.watermark import watermark_bytes

RUNS_DIR = config.WORK_DIR / "find_runs"
# Flags that are normal for a wholesale list and need no second look. Any other
# flag means the checks could not settle something, so a person should.
NOTE_ONLY = {"unit_shown_for_pack", "pack_count_unreadable", "not_studio_shot"}


class Status:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict = {"status": "running", "step": "search", "found": None, "matched": None}

    def set(self, **fields) -> None:
        self.data.update(fields)
        # Written whole, then swapped in, so the app never reads half a file.
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data))
        os.replace(tmp, self.path)

    def on_stage(self, stage: str, fields: dict) -> None:
        if stage == "download":
            self.set(step="screen", found=fields.get("downloaded_count"))
        elif stage == "screen" and "kept" in fields:
            self.set(step="judge", matched=fields["kept"])
        elif stage == "gemini_verify":
            self.set(step="confirm")


def chosen_observation(trace: dict) -> dict:
    index = (trace.get("confirm") or {}).get("chosen")
    verdict = (trace.get("gemini_verify") or {}).get("parsed_verdict") or {}
    return next((o for o in verdict.get("observations", []) if o.get("index") == index), {})


def small_photo(path: Path) -> list[dict]:
    """A flag when the product fills little of the square. Photos are never
    enlarged, so a small original stays small; correct, but worth a look."""
    with Image.open(path) as img:
        fill = product_fill(img.convert("RGB"))
    if fill >= MIN_PRODUCT_FILL:
        return []
    return [{"label": "Small photo", "why": f"The product fills only {fill:.0%} of the frame."}]


def run(run_id: str, name: str, pack: str, size: str) -> None:
    folder = RUNS_DIR / run_id
    folder.mkdir(parents=True, exist_ok=True)
    status = Status(folder / "status.json")
    status.set(name=name, pack=pack, size=size)
    try:
        record = process_product_grid(
            "photo", name, csv_pack=pack, csv_size=size,
            library_dir=folder, traces_dir=folder, on_stage=status.on_stage,
        )
        if record["status"] not in ("accepted", "review"):
            failed = record["status"] == "error"
            status.set(status="error" if failed else "none", reason=record.get("reason", ""))
            return
        status.set(step="watermark")
        plain = (folder / "photo.jpg").read_bytes()
        (folder / "image.jpg").write_bytes(watermark_bytes(plain, canonicalize_first=False))
        trace = json.loads((folder / "photo.json").read_text())
        seen = chosen_observation(trace)
        small = small_photo(folder / "photo.jpg")
        notes = [d for d in flags.assess_from_trace(record, trace).details
                 if d["code"] != "size_not_in_catalogue"]
        doubts = [d for d in notes if d["code"] not in NOTE_ONLY]
        status.set(
            status="done", check=bool(record["status"] == "review" or small or doubts),
            seen={"variant": seen.get("detected_flavour"), "size": seen.get("detected_unit_size"),
                  "pack": seen.get("detected_pack_count")},
            flags=small + [{"label": d["label"], "why": d["why"]} for d in doubts + [
                n for n in notes if n not in doubts]],
        )
    except BaseException as exc:  # a crash must not leave the screen waiting forever
        status.set(status="error", reason=str(exc)[:300])
        raise


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("run_id")
    ap.add_argument("--name", required=True)
    ap.add_argument("--pack", default="")
    ap.add_argument("--size", default="")
    args = ap.parse_args()
    run(args.run_id, args.name, args.pack, args.size)


if __name__ == "__main__":
    main()
