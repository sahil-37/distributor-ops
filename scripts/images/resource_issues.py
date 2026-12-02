#!/usr/bin/env python
"""Second attempt for products that are not uploaded and have an issue.

    python scripts/images/resource_issues.py --dry-run                      # who would be retried, and the cost
    python scripts/images/resource_issues.py --limit 20                     # small trial
    python scripts/images/resource_issues.py --buckets no_match,tier4       # only some groups
    python scripts/images/resource_issues.py --ids 103698,101031            # specific products
    python scripts/images/resource_issues.py --apply RUN_ID [--ids ...]     # accept proposed replacements

Each product is re-sourced with a wider search (pipeline.process_product with
wide=True): a text model rewrites the catalogue row into retail-style queries
aimed at what went wrong the first time, every query runs, and up to
ENHANCED_MAX_VERIFY merged candidates go to the same vision rubric.

The attempt is written to a staging area, compared with the current result,
and ends in one of three outcomes:

    promoted  the product had NO image and the attempt found one. Applied
              straight away: anything usable beats nothing, and the result
              still carries its review status and flags.
    proposed  the product ALREADY had an image and the attempt ranks higher.
              Not applied. Fewer flags is not the same as a better photo --
              the first trial swapped a correct cigarette-pack photo for a
              picture of its barcode label, because the label carried fewer
              flags -- so a person compares the two on compare.html and
              accepts the ones they want with --apply.
    kept      not better. Nothing changes.

"Higher" means accepted > review > no image, then, between two results of the
same status, a less serious worst flag (issue_level). Confidence alone never
counts, and a tie keeps the current result. Every file a promotion replaces is
copied to work/retry_runs/<run_id>/backup/ first.

Buckets (only products whose latest upload is not done, in the main batch):
    no_match       no candidate passed the rubric
    no_candidates  the search returned nothing usable
    error          sourcing failed outright
    review         picked, but below the auto-accept confidence
    tier3          accepted; worst flag is model doubt / photo quality
    tier4          accepted; worst flag is the wrong pack format shown
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from imagesourcing import config, tracelog
from imagesourcing import flags as flagmod
from imagesourcing.pipeline import (
    load_manifest,
    load_products,
    process_product,
    save_manifest_record,
)

BASE = Path(__file__).resolve().parents[2]

RUNS_DIR = config.WORK_DIR / "retry_runs"

# This many errors in a row means the network or an API quota is down, not
# that these products are hard. Stop rather than mark hundreds of products
# "kept" during an outage; a re-run picks them up again.
MAX_CONSECUTIVE_ERRORS = 5

BUCKETS = ("no_match", "no_candidates", "error", "review", "tier3", "tier4")

# Worst-flag severity for comparing two results of the same status. Mirrors
# the review tiers: a catalogue gap is nobody's fault, an unreadable detail is
# unverified rather than wrong, model doubt or a shop photo deserves a look,
# and the wrong pack format is a visible mismatch on the listing.
_LEVEL_1 = {"size_not_in_catalogue"}
_LEVEL_2 = {"pack_count_unreadable", "size_unverified", "qualifier_unconfirmed", "label_not_legible"}
_LEVEL_3 = {"low_confidence", "not_studio_shot", "assorted_row"}
_LEVEL_4 = {"pack_shown_for_single", "unit_shown_for_pack"}

_STATUS_RANK = {"accepted": 2, "review": 1}


def issue_level(codes: set[str]) -> int:
    for level, group in ((4, _LEVEL_4), (3, _LEVEL_3), (2, _LEVEL_2), (1, _LEVEL_1)):
        if codes & group:
            return level
    return 0


def rank(status: str | None, codes: set[str]) -> tuple[int, int]:
    """Higher is better. No image of any kind ranks below every pick."""
    s = _STATUS_RANK.get(status or "", 0)
    return (s, -issue_level(codes) if s else 0)


def is_better(new_status: str, new_codes: set[str], old_status: str, old_codes: set[str]) -> bool:
    return rank(new_status, new_codes) > rank(old_status, old_codes)


def has_image(status: str | None) -> bool:
    return status in _STATUS_RANK


def outcome_for(new_status: str, new_codes: set[str], old_status: str, old_codes: set[str]) -> str:
    if new_status == "error" or not is_better(new_status, new_codes, old_status, old_codes):
        return "kept"
    return "proposed" if has_image(old_status) else "promoted"


def bucket_of(status: str, codes: set[str]) -> str | None:
    if status in ("no_match", "no_candidates", "error", "review"):
        return status
    if status == "accepted":
        if codes & _LEVEL_4:
            return "tier4"
        if codes & _LEVEL_3:
            return "tier3"
    return None


# --------------------------------------------------------------------------
# Targets
# --------------------------------------------------------------------------
def fetch_candidates_from_db() -> list[dict]:
    """Not-uploaded products in the main batch, with their current flags.

    Only the "drinks" batch (work/manifest.json, which every app-triggered run
    writes) -- the three pilot batches keep their own manifests, and a
    promoted result written here would leave the product in two of them.
    """
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Try:  set -a && . ./app/.env.local && set +a")
    sql = """
        select coalesce(json_agg(t), '[]'::json) from (
          select p.id, p.name, p.status, p.reason, p.confidence,
                 coalesce(p.flags, '[]'::jsonb) as flags
          from products p
          where p.batch = 'drinks'
            and p.status in ('no_match','no_candidates','error','review','accepted')
            and coalesce((select u.state from upload_jobs u where u.product_id = p.id
                          order by u.created_at desc, u.id desc limit 1), '') <> 'done'
        ) t
    """
    out = subprocess.run(["psql", url, "-At", "-c", sql], check=True,
                         capture_output=True, text=True, timeout=120)
    return json.loads(out.stdout.strip() or "[]")


def codes_of(flag_details) -> set[str]:
    return {f.get("code") for f in (flag_details or []) if isinstance(f, dict) and f.get("code")}


def select_targets(rows: list[dict], buckets: set[str], ids: set[str] | None) -> list[dict]:
    out = []
    for r in rows:
        if ids is not None and str(r["id"]) not in ids:
            continue
        b = bucket_of(r["status"], codes_of(r["flags"]))
        if b and b in buckets:
            out.append({**r, "bucket": b})
    return out


# --------------------------------------------------------------------------
# Promotion
# --------------------------------------------------------------------------
def promote(item_id: str, record: dict, run_dir: Path, manifest: dict) -> None:
    """Move a staged attempt into the live paths, backing up what it replaces."""
    staged_img = run_dir / "library" / f"{item_id}.jpg"
    staged_trace = run_dir / "traces" / f"{item_id}.json"
    live_img = config.LIBRARY_DIR / f"{item_id}.jpg"
    live_trace = tracelog.TRACES_DIR / f"{item_id}.json"
    live_wm = config.ENHANCED_DIR / f"{item_id}.jpg"

    backup = run_dir / "backup" / item_id
    backup.mkdir(parents=True, exist_ok=True)
    for src, name in ((live_img, "library.jpg"), (live_trace, "trace.json"), (live_wm, "enhanced.jpg")):
        if src.exists():
            shutil.copy2(src, backup / name)
    if item_id in manifest:
        (backup / "manifest_record.json").write_text(json.dumps(manifest[item_id], indent=2))

    if record.get("image"):
        live_img.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_img, live_img)
        record = {**record, "image": str(live_img.relative_to(config.BASE_DIR))}
    live_trace.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(staged_trace, live_trace)
    save_manifest_record(config.MANIFEST_PATH, manifest, record)

    if record.get("status") in ("accepted", "review") and record.get("image"):
        from imagesourcing import enhance
        enhance.watermark_product_image(item_id, live_img)


def write_status(path: Path, **fields) -> None:
    current = json.loads(path.read_text()) if path.exists() else {}
    current.update(fields)
    current["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.write_text(json.dumps(current, indent=2))


def sync_app() -> None:
    sync = subprocess.run(
        [sys.executable, str(BASE / "scripts" / "images" / "push_to_web.py"), "--batch", "drinks",
         "--app-url", os.environ.get("APP_URL", "http://localhost:3000")],
        cwd=BASE, capture_output=True, text=True,
    )
    print("synced to the app" if sync.returncode == 0 else f"sync failed: {sync.stderr[-400:]}")


# --------------------------------------------------------------------------
# Comparison page
# --------------------------------------------------------------------------
def write_compare_page(run_dir: Path, run_id: str, results: list[dict]) -> Path:
    """Static before/after page for the run's proposals and promotions.

    Image paths are relative to the run directory, so the page opens straight
    from disk and stays correct for as long as the run directory exists.
    """
    up = Path("..") / ".." / ".."  # run_dir -> repo root

    def img(rel: Path | None) -> str:
        if rel is None:
            return '<div class="none">no image</div>'
        return f'<img src="{html.escape(rel.as_posix())}" loading="lazy">'

    def card(r: dict) -> str:
        pid = r["id"]
        if r["outcome"] == "proposed":
            before = up / "library" / f"{pid}.jpg"
            after = Path("library") / f"{pid}.jpg"
        else:
            had = (run_dir / "backup" / pid / "library.jpg").exists()
            before = Path("backup") / pid / "library.jpg" if had else None
            after = up / "library" / f"{pid}.jpg"
        b, a = r["before"], r["after"]
        return f"""
<section class="{r['outcome']}">
  <h2>{html.escape(pid)} &middot; {html.escape(r['name'])} <span>{r['outcome']}</span></h2>
  <div class="pair">
    <figure>{img(before)}<figcaption><b>Now:</b> {b['status']}<br>{', '.join(b['flags']) or 'no flags'}</figcaption></figure>
    <figure>{img(after)}<figcaption><b>Retry:</b> {a['status']} ({a.get('confidence')})<br>{', '.join(a['flags']) or 'no flags'}</figcaption></figure>
  </div>
  <p class="q">Queries: {html.escape(' | '.join(r.get('queries') or []))}</p>
</section>"""

    proposed = [r for r in results if r["outcome"] == "proposed"]
    promoted = [r for r in results if r["outcome"] == "promoted"]
    ids = ",".join(r["id"] for r in proposed)
    page = f"""<!doctype html><meta charset="utf-8"><title>Retry {html.escape(run_id)}</title>
<style>
body{{font:14px/1.45 -apple-system,system-ui,sans-serif;margin:24px auto;max-width:1100px;padding:0 16px;color:#222;background:#f5f4f0}}
h1{{font-size:22px}} h2{{font-size:15px;margin:0 0 8px}} h2 span{{font:11px monospace;text-transform:uppercase;padding:2px 6px;border-radius:3px;background:#eee}}
section{{background:#fff;border:1px solid #ddd;border-radius:6px;padding:14px;margin:14px 0}}
section.proposed h2 span{{background:#fbefc9}} section.promoted h2 span{{background:#d9efe1}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
figure{{margin:0}} img,.none{{width:100%;aspect-ratio:1;object-fit:contain;background:#fff;border:1px solid #eee}}
.none{{display:flex;align-items:center;justify-content:center;color:#999}}
figcaption{{font-size:12px;color:#555;margin-top:6px}} .q{{font-size:12px;color:#666}}
code{{background:#eee;padding:2px 5px;border-radius:3px;word-break:break-all}}
</style>
<h1>Retry {html.escape(run_id)}</h1>
<p>{len(promoted)} promoted (had no image; already applied). {len(proposed)} proposed (replace an existing image; not applied).</p>
<p>To accept proposals, run from the project folder:<br>
<code>.venv/bin/python resource_issues.py --apply {html.escape(run_id)} --ids {html.escape(ids)}</code><br>
Delete the ids you don't want first, or drop <code>--ids</code> to accept all of them.</p>
<h1>Proposed</h1>{''.join(card(r) for r in proposed) or '<p>None.</p>'}
<h1>Promoted</h1>{''.join(card(r) for r in promoted) or '<p>None.</p>'}
"""
    path = run_dir / "compare.html"
    path.write_text(page)
    return path


# --------------------------------------------------------------------------
# --apply
# --------------------------------------------------------------------------
def apply_proposals(run_id: str, ids: set[str] | None, no_sync: bool) -> None:
    run_dir = RUNS_DIR / run_id
    status_path = run_dir / "status.json"
    if not status_path.exists():
        sys.exit(f"no such run: {run_dir}")
    status = json.loads(status_path.read_text())
    manifest = load_manifest(config.MANIFEST_PATH)

    applied = []
    for r in status.get("results", []):
        if r["outcome"] != "proposed" or (ids is not None and r["id"] not in ids):
            continue
        current = manifest.get(r["id"], {}).get("status")
        if current != r["before"]["status"]:
            # Something else changed this product since the run (a manual
            # decision, another sourcing run). Don't overwrite it blind.
            print(f"skip {r['id']}: status is now {current!r}, was {r['before']['status']!r} at retry time")
            continue
        record = json.loads((run_dir / "records" / f"{r['id']}.json").read_text())
        promote(r["id"], record, run_dir, manifest)
        r["outcome"] = "applied"
        applied.append(r["id"])
        print(f"applied {r['id']} {r['name']}")

    write_status(status_path, results=status.get("results", []))
    print(f"{len(applied)} proposal(s) applied")
    if applied and not no_sync:
        sync_app()


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--buckets", default=",".join(BUCKETS),
                    help=f"comma-separated, from: {', '.join(BUCKETS)} (default: all)")
    ap.add_argument("--ids", default=None, help="comma-separated item numbers (still must qualify)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true", help="list targets and estimated calls; change nothing")
    ap.add_argument("--apply", metavar="RUN_ID", default=None,
                    help="promote a finished run's proposed replacements (all, or --ids)")
    ap.add_argument("--catalogue-file", default=str(config.DATA_DIR / "all products.xlsx"))
    ap.add_argument("--no-sync", action="store_true", help="skip push_to_web.py at the end")
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()

    ids = {s.strip() for s in args.ids.split(",") if s.strip()} if args.ids else None
    if args.apply:
        apply_proposals(args.apply, ids, args.no_sync)
        return

    buckets = {b.strip() for b in args.buckets.split(",") if b.strip()}
    unknown = buckets - set(BUCKETS)
    if unknown:
        sys.exit(f"unknown bucket(s): {', '.join(sorted(unknown))}")

    targets = select_targets(fetch_candidates_from_db(), buckets, ids)
    catalogue = {r["id"]: r for r in load_products(Path(args.catalogue_file))}
    missing = [t for t in targets if str(t["id"]) not in catalogue]
    targets = [t for t in targets if str(t["id"]) in catalogue]
    if args.limit:
        targets = targets[: args.limit]

    by_bucket: dict[str, int] = {}
    for t in targets:
        by_bucket[t["bucket"]] = by_bucket.get(t["bucket"], 0) + 1
    n = len(targets)
    print(f"{n} product(s) to retry: " + ", ".join(f"{k} {v}" for k, v in sorted(by_bucket.items())))
    if missing:
        print(f"{len(missing)} qualifying product(s) skipped: not in {Path(args.catalogue_file).name}")
    print(f"at most {n} text-model calls, {n * config.ENHANCED_MAX_QUERIES} image searches, "
          f"{n} vision calls of up to {config.ENHANCED_MAX_VERIFY} images each")
    if args.dry_run or not targets:
        return

    run_id = args.run_id or time.strftime("retry-%Y%m%dT%H%M%SZ", time.gmtime())
    run_dir = RUNS_DIR / run_id
    (run_dir / "records").mkdir(parents=True, exist_ok=True)
    status_path = run_dir / "status.json"
    write_status(status_path, run_id=run_id, status="running", total=n, done=0, results=[])

    manifest = load_manifest(config.MANIFEST_PATH)
    results = []
    consecutive_errors = 0
    try:
        for i, t in enumerate(targets, 1):
            item_id = str(t["id"])
            row = catalogue[item_id]
            write_status(status_path, done=i - 1, current_name=row["name"])
            prior = {"status": t["status"], "reason": t.get("reason"), "flags": t["flags"]}
            try:
                record = process_product(
                    item_id, row["name"], mock=False,
                    csv_pack=row.get("csv_pack", ""), csv_size=row.get("csv_size", ""),
                    wide=True, prior=prior,
                    library_dir=run_dir / "library", traces_dir=run_dir / "traces",
                )
            except Exception as exc:  # never let one product end the run
                record = {"id": item_id, "name": row["name"], "status": "error",
                          "confidence": 0.0, "source": "", "image": "", "reason": f"unhandled: {exc}"}
            (run_dir / "records" / f"{item_id}.json").write_text(json.dumps(record, indent=2))

            trace_path = run_dir / "traces" / f"{item_id}.json"
            trace = json.loads(trace_path.read_text()) if trace_path.exists() else {}
            new_codes = set(flagmod.assess_from_trace(record, trace).flags)
            old_codes = codes_of(t["flags"])
            outcome = outcome_for(record["status"], new_codes, t["status"], old_codes)
            if outcome == "promoted":
                promote(item_id, record, run_dir, manifest)
            elif outcome == "kept":
                # Keep the trace for the report; a losing image is never used.
                (run_dir / "library" / f"{item_id}.jpg").unlink(missing_ok=True)

            results.append({
                "id": item_id, "name": row["name"], "bucket": t["bucket"], "outcome": outcome,
                "before": {"status": t["status"], "flags": sorted(old_codes)},
                "after": {"status": record["status"], "flags": sorted(new_codes),
                          "confidence": record.get("confidence")},
                "queries": (trace.get("search") or {}).get("queries"),
            })
            write_status(status_path, done=i, results=results)
            consecutive_errors = consecutive_errors + 1 if record["status"] == "error" else 0
            print(f"[{i}/{n}] {row['name'][:48]:48} {t['status']:>13} -> {record['status']:<13}"
                  f"  {outcome.upper() if outcome != 'kept' else ''}", flush=True)
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                print(f"\nstopping: {consecutive_errors} errors in a row "
                      f"(last: {str(record.get('reason'))[:160]}). Check the network and "
                      "API quotas, then re-run the same command to continue.")
                write_status(status_path, stopped_early=True,
                             stop_reason=str(record.get("reason"))[:300])
                break
    except BaseException as exc:
        write_status(status_path, status="error", error=str(exc)[:500])
        raise

    counts = {o: sum(r["outcome"] == o for r in results) for o in ("promoted", "proposed", "kept")}
    write_status(status_path, status="done", current_name="", **counts)
    page = write_compare_page(run_dir, run_id, results)
    print(f"\n{counts['promoted']} promoted, {counts['proposed']} proposed, {counts['kept']} kept.")
    print(f"Compare before/after: {page}")

    if counts["promoted"] and not args.no_sync:
        sync_app()


if __name__ == "__main__":
    main()
