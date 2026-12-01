#!/usr/bin/env python
"""Pick the accepted, not-yet-uploaded images that are good enough to upload,
by rule rather than by eye, and stage their watermarked files.

    python upload_ready.py                  # list counts and stage the files
    python upload_ready.py --exclude 100,2126

Good enough means all of:
  - status accepted, and the latest upload is not 'done'
  - no doubt about the product or the photograph: none of low_confidence,
    not_studio_shot, assorted_row. Pack/single mismatches, unreadable size
    or count, and size_not_in_catalogue are allowed -- the picking rubric
    already counts "one unit shown" and "pack shown" as acceptable tiers,
    and a correct product photo beats an empty listing.
  - the product fills at least MIN_PRODUCT_FILL of the frame, and the image
    is not blank
  - a watermarked file exists and is newer than the plain one

Stages files in work/upload_ready/<date>/ for bulk_upload_woopsa.py.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from PIL import Image  # noqa: E402

from lowprice import config  # noqa: E402
from lowprice.phase1 import process  # noqa: E402

DOUBT_FLAGS = {"low_confidence", "not_studio_shot", "assorted_row"}


def not_uploaded_accepted() -> list[dict]:
    sql = """select coalesce(json_agg(t), '[]') from (
      select p.id::text id, p.name, coalesce(p.flags, '[]'::jsonb) flags from products p
      where p.status = 'accepted'
        and coalesce((select u.state from upload_jobs u where u.product_id = p.id
                      order by u.created_at desc, u.id desc limit 1), '') <> 'done') t"""
    out = subprocess.run(["psql", os.environ["DATABASE_URL"], "-At", "-c", sql],
                         check=True, capture_output=True, text=True, timeout=120)
    return json.loads(out.stdout.strip() or "[]")


def judge(row: dict) -> str | None:
    """None if good enough, else the reason it is not."""
    codes = {f.get("code") for f in row["flags"] if isinstance(f, dict)}
    if codes & DOUBT_FLAGS:
        return "doubt: " + ",".join(sorted(codes & DOUBT_FLAGS))
    lib = config.LIBRARY_DIR / f"{row['id']}.jpg"
    wm = config.ENHANCED_DIR / f"{row['id']}.jpg"
    if not lib.exists() or not wm.exists():
        return "image file missing"
    if wm.stat().st_mtime < lib.stat().st_mtime:
        return "watermark older than image"
    img = Image.open(lib).convert("RGB")
    if why := process.blank_reason(img):
        return why
    if process.product_fill(img) < process.MIN_PRODUCT_FILL:
        return "product too small in frame"
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--exclude", default="", help="item numbers held back by hand")
    ap.add_argument("--sample", type=int, default=30, help="print a random sample to spot-check")
    args = ap.parse_args()
    held = {s.strip() for s in args.exclude.split(",") if s.strip()}

    rows = [r for r in not_uploaded_accepted() if r["id"] not in held]
    verdicts = {r["id"]: judge(r) for r in rows}
    ok = [r for r in rows if verdicts[r["id"]] is None]
    reasons: dict[str, int] = {}
    for v in verdicts.values():
        if v:
            key = v.split(":")[0] if v.startswith("doubt") else v
            reasons[key] = reasons.get(key, 0) + 1
    print(f"{len(rows)} accepted and not uploaded ({len(held)} held back by hand)")
    print(f"good enough: {len(ok)}")
    for k, n in sorted(reasons.items(), key=lambda x: -x[1]):
        print(f"  not: {n:4}  {k}")

    out = config.WORK_DIR / "upload_ready" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    for r in ok:
        shutil.copy2(config.ENHANCED_DIR / f"{r['id']}.jpg", out / f"{r['id']}.jpg")
    (out / "ids.json").write_text(json.dumps([r["id"] for r in ok]))
    sample = random.Random(1).sample(ok, min(args.sample, len(ok)))
    (out / "sample.json").write_text(json.dumps([r["id"] for r in sample]))
    print(f"staged in {out}")


if __name__ == "__main__":
    main()
