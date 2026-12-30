"""Run sourcing methods side by side on the same products, changing nothing live.

    python scripts/images/compare_methods.py --ids 900001,900002 --run-id cmp-1
    python scripts/images/compare_methods.py --sample --run-id cmp-1      # built-in test set

Methods (see METHODS):
  wide         the current second attempt: up to 20 photos in one call
  grid         screen 2x2 grids, then finalists + close-ups (flash-lite)
  grid-strong  the same, with a stronger model for the final pick only

Fairness: every method searches the same queries (the enhancer runs once per
product), and searches, downloads and screening calls are cached in-process,
so differences come from how the photos are judged, not from what was found.

Writes work/method_compare/<run_id>/: one folder per method (library/,
traces/), results.json, and compare.html showing the live image next to each
method's pick. Nothing outside that folder is touched.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from imagesourcing import config
from imagesourcing import flags as flagmod
from imagesourcing.grid_pipeline import process_product_grid
from imagesourcing.phase1 import process, query_enhance, screen, search
from imagesourcing.phase1.normalize import normalize_name
from imagesourcing.pipeline import load_products, process_product

OUT_DIR = config.WORK_DIR / "method_compare"
STRONG_MODEL = os.environ.get("COMPARE_STRONG_MODEL", "gemini-3.8-flash")
METHODS = ("wide", "grid", "grid-strong")


# --------------------------------------------------------------------------
# Caches: identical inputs across methods
# --------------------------------------------------------------------------
def install_caches() -> None:
    lock = threading.Lock()
    searches: dict[tuple, list] = {}
    downloads: dict[str, bytes | Exception] = {}
    screens: dict[tuple, dict] = {}

    real_search, real_download, real_screen = (
        search.get_candidates, process.download_image, screen.screen_grid)

    def cached_search(q, mock=False, count=None):
        key = (q, count)
        with lock:
            if key in searches:
                return searches[key]
        res = real_search(q, mock=mock, count=count)
        with lock:
            searches[key] = res
        return res

    def cached_download(c):
        with lock:
            hit = downloads.get(c.url)
        if isinstance(hit, process.ProcessError):
            raise hit
        if hit is not None:
            return hit
        try:
            raw = real_download(c)
        except process.ProcessError as exc:  # remember failures too
            with lock:
                downloads[c.url] = exc
            raise
        with lock:
            downloads[c.url] = raw
        return raw

    def cached_screen(name, grid, n, unit_size="", pack_count=1):
        key = (name, n, hashlib.sha1(grid.tobytes()).hexdigest())
        with lock:
            if key in screens:
                return screens[key]
        res = real_screen(name, grid, n, unit_size, pack_count)
        with lock:
            screens[key] = res
        return res

    search.get_candidates = cached_search
    process.download_image = cached_download
    screen.screen_grid = cached_screen


# --------------------------------------------------------------------------
# Test set
# --------------------------------------------------------------------------
def psql_json(sql: str) -> list[dict]:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Try:  set -a && . ./web/.env.local && set +a")
    out = subprocess.run(["psql", url, "-At", "-c", f"select coalesce(json_agg(t), '[]'::json) from ({sql}) t"],
                         check=True, capture_output=True, text=True, timeout=120)
    return json.loads(out.stdout.strip() or "[]")


def fetch_rows(ids: list[str]) -> dict[str, dict]:
    id_list = ",".join(f"'{i}'" for i in ids if i.isdigit())
    rows = psql_json(f"select id, name, status, reason, coalesce(flags,'[]'::jsonb) as flags "
                     f"from products where id::text in ({id_list})")
    return {str(r["id"]): r for r in rows}


def _trial_ids() -> list[str]:
    """The hand-checked trial products, one item id per line, kept with the run
    data (work/trial_ids.txt) rather than in the code."""
    path = Path(__file__).resolve().parents[2] / "work" / "trial_ids.txt"
    if not path.exists():
        return []
    return [x.strip() for x in path.read_text().split() if x.strip()]


TRIAL_IDS = _trial_ids()


def sample_ids(seed: int = 7) -> dict[str, str]:
    """{id: group}: trial products, a seeded sample of each issue group, and
    clean uploaded products as controls (a method must not make those worse)."""
    import resource_issues as ri

    rng = random.Random(seed)
    groups: dict[str, str] = {i: "trial" for i in TRIAL_IDS}
    issues = ri.select_targets(ri.fetch_candidates_from_db(), set(ri.BUCKETS), None)
    per_bucket = {"no_match": 10, "tier4": 8, "tier3": 5, "review": 5, "no_candidates": 2}
    for bucket, n in per_bucket.items():
        pool = sorted(str(t["id"]) for t in issues if t["bucket"] == bucket and str(t["id"]) not in groups)
        for i in rng.sample(pool, min(n, len(pool))):
            groups[i] = bucket
    clean = psql_json("""
        select p.id from products p
        where p.batch = 'drinks' and p.status = 'accepted'
          and coalesce(jsonb_array_length(p.flags), 0) = 0
          and (select u.state from upload_jobs u where u.product_id = p.id
               order by u.created_at desc, u.id desc limit 1) = 'done'
        order by p.id""")
    for i in rng.sample(sorted(str(r["id"]) for r in clean), min(7, len(clean))):
        groups[i] = "control"
    return groups


# --------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------
def run_one(item_id: str, row: dict, db: dict, run_dir: Path, methods: list[str]) -> dict:
    prior = {"status": db.get("status"), "reason": db.get("reason"), "flags": db.get("flags")}
    product = normalize_name(row["name"], pack_count=row.get("csv_pack", ""), unit_size=row.get("csv_size", ""))
    pack = int(row["csv_pack"]) if str(row.get("csv_pack", "")).isdigit() else 1
    enh: dict = {}
    queries = [product.query] + query_enhance.enhance_queries(
        row["name"], product.query, unit_size=row.get("csv_size", ""), pack_count=pack,
        prior=prior, max_new=config.GRID_MAX_QUERIES - 1, trace_out=enh)

    out = {"id": item_id, "name": row["name"], "before": {"status": db.get("status"),
           "flags": sorted(flagmod_codes(db.get("flags")))}, "queries": queries, "methods": {}}
    for m in methods:
        d = run_dir / m
        t0 = time.time()
        try:
            if m == "wide":
                rec = process_product(item_id, row["name"], mock=False, csv_pack=row.get("csv_pack", ""),
                                      csv_size=row.get("csv_size", ""), wide=True, prior=prior,
                                      library_dir=d / "library", traces_dir=d / "traces",
                                      queries_override=queries)
            else:
                rec = process_product_grid(item_id, row["name"], row.get("csv_pack", ""),
                                           row.get("csv_size", ""), prior=prior,
                                           library_dir=d / "library", traces_dir=d / "traces",
                                           final_model=STRONG_MODEL if m == "grid-strong" else None,
                                           queries_override=queries)
        except Exception as exc:  # one product must not end the comparison
            rec = {"id": item_id, "status": "error", "reason": f"unhandled: {exc}", "image": ""}
        tp = d / "traces" / f"{item_id}.json"
        trace = json.loads(tp.read_text()) if tp.exists() else {}
        codes = sorted(flagmod.assess_from_trace(rec, trace).flags) if rec.get("status") != "error" else []
        usage = (trace.get("gemini_verify") or {}).get("usage") or {}
        out["methods"][m] = {"status": rec.get("status"), "confidence": rec.get("confidence"),
                             "flags": codes, "reason": rec.get("reason"), "image": rec.get("image") or "",
                             "seconds": round(time.time() - t0, 1),
                             "final_prompt_tokens": usage.get("prompt_tokens")}
    return out


def flagmod_codes(flag_details) -> set[str]:
    return {f.get("code") for f in (flag_details or []) if isinstance(f, dict) and f.get("code")}


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def write_page(run_dir: Path, results: list[dict], groups: dict[str, str], methods: list[str]) -> Path:
    def img(path: str) -> str:
        if not path:
            return '<div class="none">no image</div>'
        rel = os.path.relpath(config.BASE_DIR / path, run_dir)
        return f'<img src="{html.escape(rel)}" loading="lazy">'

    rows = []
    for r in results:
        live = config.LIBRARY_DIR / f"{r['id']}.jpg"
        live_rel = str(live.relative_to(config.BASE_DIR)) if live.exists() and r["before"]["status"] not in (
            "no_match", "no_candidates", "error") else ""
        cells = [f'<td><b>{html.escape(r["name"])}</b><br><small>{r["id"]} · {groups.get(r["id"], "")}'
                 f'<br>queries: {html.escape(" | ".join(r["queries"]))}</small></td>',
                 f'<td>{img(live_rel)}<small>{r["before"]["status"]}<br>{", ".join(r["before"]["flags"])}</small></td>']
        for m in methods:
            x = r["methods"].get(m, {})
            cells.append(f'<td>{img(x.get("image", ""))}<small>{x.get("status")} {x.get("confidence") or ""}'
                         f'<br>{", ".join(x.get("flags") or [])}<br>{html.escape(str(x.get("reason") or "")[:160])}'
                         f'</small></td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = "".join(f"<th>{m}</th>" for m in methods)
    page = run_dir / "compare.html"
    page.write_text(f"""<!doctype html><meta charset="utf-8"><title>Method comparison</title>
<style>body{{font:13px system-ui;margin:16px}}table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;
padding:6px;vertical-align:top;max-width:260px}}img{{width:220px;height:220px;object-fit:contain;display:block}}
.none{{width:220px;height:220px;display:flex;align-items:center;justify-content:center;background:#f3f3f3;color:#888}}
small{{color:#555}}</style><table><tr><th>product</th><th>live now</th>{head}</tr>{"".join(rows)}</table>""")
    return page


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ids", default=None)
    ap.add_argument("--sample", action="store_true", help="use the built-in test set")
    ap.add_argument("--methods", default=",".join(METHODS))
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--workers", type=int, default=3, help="products in parallel")
    ap.add_argument("--catalogue-file", default=str(config.DATA_DIR / "all products.xlsx"))
    args = ap.parse_args()

    methods = [m.strip() for m in args.methods.split(",") if m.strip()]
    if bad := set(methods) - set(METHODS):
        sys.exit(f"unknown method(s): {', '.join(sorted(bad))}")
    if args.sample:
        groups = sample_ids()
    elif args.ids:
        groups = {i.strip(): "" for i in args.ids.split(",") if i.strip()}
    else:
        sys.exit("give --ids or --sample")

    catalogue = {r["id"]: r for r in load_products(Path(args.catalogue_file))}
    missing = [i for i in groups if i not in catalogue]
    ids = [i for i in groups if i in catalogue]
    db = fetch_rows(ids)
    run_id = args.run_id or time.strftime("cmp-%Y%m%dT%H%M%SZ", time.gmtime())
    run_dir = OUT_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "groups.json").write_text(json.dumps(groups, indent=1))
    print(f"{len(ids)} products, methods: {', '.join(methods)}"
          + (f" ({len(missing)} not in catalogue: {', '.join(missing)})" if missing else ""), flush=True)

    install_caches()
    results: list[dict] = []
    lock = threading.Lock()

    def job(item_id: str):
        r = run_one(item_id, catalogue[item_id], db.get(item_id, {}), run_dir, methods)
        with lock:
            results.append(r)
            (run_dir / "results.json").write_text(json.dumps(results, indent=1))
            summary = "  ".join(f"{m}={r['methods'][m]['status']}" for m in methods)
            print(f"[{len(results)}/{len(ids)}] {item_id} {r['name'][:40]:40} {summary}", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(job, ids))

    order = {i: k for k, i in enumerate(ids)}
    results.sort(key=lambda r: order[r["id"]])
    (run_dir / "results.json").write_text(json.dumps(results, indent=1))
    print(f"\ncompare page: {write_page(run_dir, results, groups, methods)}")


if __name__ == "__main__":
    main()
