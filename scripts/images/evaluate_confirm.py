"""Score the single-photo confirmation against photos a person has judged.

    python scripts/images/evaluate_confirm.py LABELS.csv IMAGE_DIR [--limit 20]

LABELS.csv has the columns id, name, pack, size, approved (yes/no); IMAGE_DIR
holds <id>.jpg. Makes one small vision call per photo, writes nothing to the
catalogue, and prints both kinds of mistake: approved photos the check stops,
and held-back photos it lets through. Run it after any change to
CONFIRM_PROMPT or decide_confirmation. Labels from a real catalogue are
confidential: keep them out of the repository.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from imagesourcing import config
from imagesourcing.phase1 import process, verify

WORKERS = 12


def outcome(c: verify.Confirmation) -> str:
    """What the pipeline would do with this photo."""
    if not (c.shows_front and c.same_product) or c.confidence < config.REVIEW_LOW:
        return "reject"
    return "publish" if c.confidence >= config.AUTO_ACCEPT else "review"


def judge(row: dict, images: Path) -> dict:
    try:
        img = process.trim_background(process.open_rgb((images / f"{row['id']}.jpg").read_bytes()))
        jpeg = process.encode_jpeg(img, max_side=process.MODEL_MAX_SIDE)
        c = verify.confirm_choice(row["name"], jpeg, row["size"], int(row["pack"] or 1))
    except (OSError, verify.VerifyError, process.ProcessError) as exc:
        return {**row, "outcome": "error", "error": str(exc)[:200]}
    return {**row, "outcome": outcome(c), **c.model_dump()}


def summary(results: list[dict]) -> str:
    lines = []
    for label, title in (("yes", "approved by a person"), ("no", "held back by a person")):
        group = [r for r in results if r["approved"] == label]
        counts = {k: sum(r["outcome"] == k for r in group) for k in ("publish", "review", "reject", "error")}
        lines.append(f"{title:<22} {len(group):>4}   " + "  ".join(f"{k} {n}" for k, n in counts.items()))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("labels", type=Path)
    ap.add_argument("images", type=Path)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", type=Path, help="write every answer to this JSON file")
    args = ap.parse_args()
    with open(args.labels, newline="") as fh:
        rows = list(csv.DictReader(fh))[: args.limit]
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda r: judge(r, args.images), rows))
    if args.out:
        args.out.write_text(json.dumps(results, indent=1))
    print(summary(results))
    return 1 if any(r["outcome"] == "error" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
