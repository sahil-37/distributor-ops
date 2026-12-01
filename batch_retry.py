#!/usr/bin/env python
"""Second attempt for products with issues, grid mode, via the Gemini Batch API.

    python batch_retry.py --dry-run                         # targets + estimate
    python batch_retry.py --limit 20 --run-id batch-try-1   # small run
    python batch_retry.py --run-id batch-try-1              # resume / continue

Same targets and outcome rules as resource_issues.py (products in the main
batch not yet uploaded: no image, in review, or flagged tier 3/4), and the
same grid-mode steps as grid_pipeline.py. The difference is where the two
vision rounds go: every product's screening calls are sent as batch jobs,
then every product's final call -- about half the price of normal calls, and
asynchronous (Google allows up to 24 hours per job; small jobs take minutes).

Stages, each saved to work/retry_runs/<run_id>/ before the next starts, so
the same command resumes a stopped run from where it got to:

  1. prepare   queries, search, downloads, blank filter, grid requests
               (normal calls: query enhancer, Serper, image hosts)
  2. screen    batch job(s): one request per 2x2 grid
  3. finals    shortlist, re-download finalists, trim + close-ups,
               final requests on GRID_FINAL_MODEL
  4. final     batch job(s): one request per product
  5. finish    gate, single-photo confirmation (normal calls), decision,
               then promote / propose / keep exactly as resource_issues.py

Candidate photos are not kept between stages (the disk is small); request
files are deleted once uploaded. Proposals are applied with
`resource_issues.py --apply <run_id>`, and compare.html shows them.
"""
from __future__ import annotations

import argparse
import faulthandler
import json
import logging
import os
import shutil
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import flags as flagmod  # noqa: E402
import resource_issues as ri  # noqa: E402
from lowprice import batch_gemini as bg  # noqa: E402
from lowprice import config  # noqa: E402
from lowprice import grid_pipeline as gp
from lowprice.phase1 import process, screen, verify  # noqa: E402
from lowprice.phase1.search import Candidate  # noqa: E402
from lowprice.pipeline import load_manifest, load_products  # noqa: E402
from lowprice.tracelog import Trace  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("batch_retry")
for noisy in ("httpx", "google_genai", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

MIN_FREE_BYTES = 6 * 1024**3
# Smaller files mean more jobs but each stays under per-tier limits on
# queued tokens; a job that is refused is retried on the next poll.
REQUEST_FILE_BYTES = 400 * 1024**2
GRID_JPEG_QUALITY = 85
PREPARE_WORKERS = 6
PREPARE_DEADLINE_SECONDS = 240
FINISH_WORKERS = 8
# Buckets with no image first: their results apply automatically.
BUCKET_ORDER = ("no_match", "no_candidates", "error", "review", "tier3", "tier4")


# --------------------------------------------------------------------------
# Run state on disk
# --------------------------------------------------------------------------
class Run:
    def __init__(self, run_id: str):
        self.id = run_id
        self.dir = ri.RUNS_DIR / run_id
        self.products = self.dir / "products"
        self.finals = self.dir / "finalists"
        self.requests = self.dir / "requests"
        for d in (self.products, self.finals, self.requests, self.dir / "records",
                  self.dir / "library", self.dir / "traces"):
            d.mkdir(parents=True, exist_ok=True)
        self.state_path = self.dir / "state.json"
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.lock = threading.Lock()

    def save(self) -> None:
        with self.lock:
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=1))
            tmp.replace(self.state_path)

    def product(self, item_id: str) -> dict:
        p = self.products / f"{item_id}.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def put(self, item_id: str, data: dict) -> None:
        p = self.products / f"{item_id}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(p)

    def status(self, **fields) -> None:
        ri.write_status(self.dir / "status.json", run_id=self.id, **fields)


def free_bytes() -> int:
    return shutil.disk_usage(config.WORK_DIR).free


def with_deadline(fn, seconds: float, on_fail):
    """fn() in a daemon thread; on_fail(reason) if it raises or overruns.

    A product's preparation once sat idle for 8+ minutes, blocked on a network
    call that none of the per-request timeouts caught, and stalled the whole
    run with it. A daemon thread that overruns is abandoned (it cannot block
    exit); the product is recorded as an error and a later run retries it.
    """
    box: dict = {}

    def target():
        try:
            box["value"] = fn()
        except Exception as exc:  # one product must not stop the run
            box["error"] = f"unhandled: {exc}"

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        log.warning("gave up after %ds (stack dump: kill -USR1 %d)", seconds, os.getpid())
        return on_fail(f"timed out after {int(seconds)}s preparing candidates")
    if "error" in box:
        return on_fail(box["error"])
    return box["value"]


_QUOTA_MARKERS = ("RESOURCE_EXHAUSTED", "prepayment credits", "spending cap", "exceeded your current quota")


def is_quota_error(record: dict) -> bool:
    return record.get("status") == "error" and any(m in str(record.get("reason")) for m in _QUOTA_MARKERS)


def cand_dict(c: Candidate) -> dict:
    return {"url": c.url, "source": c.source, "width": c.width, "height": c.height,
            "title": c.title, "snippet": c.snippet}


def restore_trace(run: Run, item_id: str, name: str, stages: dict) -> Trace:
    t = Trace(item_id, name, traces_dir=run.dir / "traces")
    t.stages.update(stages or {})
    return t


# --------------------------------------------------------------------------
# Stage 1: prepare
# --------------------------------------------------------------------------
def prepare_all(run: Run, targets: list[dict], catalogue: dict) -> None:
    writer = bg.JsonlWriter(run.requests, "screen", REQUEST_FILE_BYTES)
    wlock = threading.Lock()
    todo = [t for t in targets if not run.product(str(t["id"])).get("prepared")]
    log.info("prepare: %d of %d product(s) to go", len(todo), len(targets))
    done = [0]

    def one(t: dict) -> None:
        item_id = str(t["id"])
        row = catalogue[item_id]
        base = {"id": item_id, "name": row["name"]}
        prior = {"status": t["status"], "reason": t.get("reason"), "flags": t["flags"]}
        trace = Trace(item_id, row["name"], traces_dir=run.dir / "traces")
        trace.log_stage("method", method="grid-batch", final_model=run.state["final_model"])
        data = {"id": item_id, "name": row["name"], "csv_pack": row.get("csv_pack", ""),
                "csv_size": row.get("csv_size", ""), "prior": prior, "bucket": t["bucket"]}
        pool = with_deadline(
            lambda: gp.prepare(base, data["csv_pack"], data["csv_size"], trace, prior),
            PREPARE_DEADLINE_SECONDS,
            lambda why: gp._record(base, "error", why))
        if isinstance(pool, gp.Pool):
            groups = screen.plan_grids(len(pool.images))
            requests = []
            for g, idxs in enumerate(groups):
                grid = screen.make_grid([pool.images[i] for i in idxs])
                jpeg = process.encode_jpeg(grid, quality=GRID_JPEG_QUALITY)
                prompt = screen.prompt_for(pool.original, len(idxs), pool.unit_size, pool.pack_count)
                requests.append((f"{item_id}|{g}", bg.build_request(
                    [bg.text_part(prompt), bg.image_part(jpeg)], screen.ScreenResult,
                    temperature=config.VERIFY_TEMPERATURE)))
            with wlock:
                for key, req in requests:
                    writer.add(key, req)
            data.update(original=pool.original, pack_count=pool.pack_count,
                        pool=[cand_dict(c) for c in pool.candidates], groups=groups)
        else:
            data["record"] = pool
        data["stages"] = trace.stages
        data["prepared"] = True
        run.put(item_id, data)
        with wlock:
            done[0] += 1
            if done[0] % 25 == 0 or done[0] == len(todo):
                log.info("prepare: %d/%d", done[0], len(todo))
                run.status(status="preparing", prepared=done[0], to_prepare=len(todo))

    with ThreadPoolExecutor(max_workers=PREPARE_WORKERS) as pool_ex:
        list(pool_ex.map(one, todo))
    run.state.setdefault("files", {})["screen"] = [str(f) for f in writer.files if f.exists()]
    run.state["stage"] = "screen"
    run.save()


# --------------------------------------------------------------------------
# Batch rounds (stages 2 and 4)
# --------------------------------------------------------------------------
def submit_pending(run: Run, round_name: str, model: str) -> None:
    jobs = run.state.setdefault("jobs", {}).setdefault(round_name, [])
    submitted = {j["file"] for j in jobs}
    for f in run.state.get("files", {}).get(round_name, []):
        path = Path(f)
        if f in submitted or not path.exists() or path.stat().st_size == 0:
            continue
        try:
            name = bg.submit(path, model, f"lowprice-{run.id}-{path.stem}")
        except Exception as exc:  # e.g. queued-token limit: try again next poll
            log.warning("could not submit %s yet: %s", path.name, str(exc)[:200])
            continue
        jobs.append({"file": f, "job": name, "state": "JOB_STATE_PENDING"})
        run.save()
        path.unlink()  # uploaded; the disk is small


def run_round(run: Run, round_name: str, model: str, wait: bool) -> bool:
    """Submit, poll and collect one round. Returns True once all results are
    saved to <round>_results.json."""
    out_path = run.dir / f"{round_name}_results.json"
    if out_path.exists():
        return True
    files = run.state.get("files", {}).get(round_name, [])
    if not files:  # every product ended before this round
        out_path.write_text("{}")
        return True
    while True:
        submit_pending(run, round_name, model)
        jobs = run.state["jobs"].get(round_name, [])
        for j in jobs:
            if j["state"] not in bg.DONE_STATES:
                try:
                    j["state"] = bg.state(j["job"]).state.name
                except Exception as exc:
                    log.warning("poll failed for %s: %s", j["job"], str(exc)[:120])
        run.save()
        all_submitted = all(any(j["file"] == f for j in jobs) for f in files)
        done = all_submitted and all(j["state"] in bg.DONE_STATES for j in jobs)
        counts: dict[str, int] = {}
        for j in jobs:
            counts[j["state"]] = counts.get(j["state"], 0) + 1
        run.status(status=f"{round_name} batch", jobs=counts)
        log.info("%s round: %s", round_name, counts or "nothing submitted yet")
        if done:
            break
        if not wait:
            return False
        time.sleep(60)

    merged: dict[str, dict] = {}
    for j in jobs:
        if j["state"] != "JOB_STATE_SUCCEEDED":
            log.warning("%s job %s ended %s; its products count as errors", round_name, j["job"], j["state"])
            continue
        merged.update(bg.results(j["job"]))
    out_path.write_text(json.dumps(merged))
    return True


# --------------------------------------------------------------------------
# Stage 3: finalists
# --------------------------------------------------------------------------
def parse_screen(text_or_error: dict | None, n: int):
    if not text_or_error or "error" in text_or_error:
        return None, (text_or_error or {}).get("error", "no answer")
    try:
        return screen.verdicts_from(screen.ScreenResult.model_validate_json(text_or_error["text"]), n), None
    except Exception as exc:
        return None, f"unparseable screen answer: {exc}"[:300]


def build_finals(run: Run, ids: list[str]) -> None:
    results = json.loads((run.dir / "screen_results.json").read_text())
    writer = bg.JsonlWriter(run.requests, "final", REQUEST_FILE_BYTES)
    wlock = threading.Lock()

    def one(item_id: str) -> None:
        data = run.product(item_id)
        if data.get("record") or data.get("finals_built"):
            return
        groups = data["groups"]
        answers = [parse_screen(results.get(f"{item_id}|{g}"), len(idxs)) for g, idxs in enumerate(groups)]
        trace = restore_trace(run, item_id, data["name"], data["stages"])
        base = {"id": item_id, "name": data["name"]}
        if all(err for _, err in answers):
            data["record"] = gp._record(base, "error", "every screening call failed: " + (answers[0][1] or "")[:300])
        else:
            records = screen.records_from(groups, answers)
            finalists = screen.shortlist(records)
            urls = [c["url"] for c in data["pool"]]
            gp.log_screen(trace, urls, records, finalists)
            if not finalists:
                reason = "screen: no photo looked like this product"
                trace.log_stage("decision", status="no_match", reason=reason)
                data["record"] = gp._record(base, "no_match", reason)
            else:
                cands = [Candidate(**data["pool"][i]) for i in finalists]
                fetched = gp.download_all(cands)
                ok = [f for f in fetched if isinstance(f, tuple)]
                if not ok:
                    data["record"] = gp._record(base, "error", "finalists could not be downloaded again")
                else:
                    imgs = [process.open_rgb(j) for _, _, j in ok]
                    fin = gp.finalist_payload([c for c, _, _ in ok], [b"" for _ in ok], imgs)
                    d = run.finals / item_id
                    d.mkdir(exist_ok=True)
                    for k, jpeg in enumerate(fin.jpegs):
                        (d / f"{k}.jpg").write_bytes(jpeg)
                    prompt, labelled, schema = verify.build_contents(
                        data["original"], fin.jpegs, data["csv_size"], data["pack_count"], fin.closeups)
                    parts = [bg.text_part(prompt)]
                    for label, jpeg in labelled:
                        parts += [bg.text_part(label), bg.image_part(jpeg)]
                    req = bg.build_request(parts, schema, system=verify.SYSTEM_PROMPT,
                                           temperature=config.VERIFY_TEMPERATURE)
                    with wlock:
                        writer.add(item_id, req)
                    data.update(finalists=[cand_dict(c) for c in fin.candidates], final_prompt=prompt,
                                final_schema=schema.__name__,
                                closeups_per_candidate=[len(c) for c in fin.closeups])
        data["stages"] = trace.stages
        data["finals_built"] = True
        run.put(item_id, data)

    with ThreadPoolExecutor(max_workers=PREPARE_WORKERS) as ex:
        list(ex.map(one, ids))
    run.state.setdefault("files", {})["final"] = [str(f) for f in writer.files if f.exists()]
    run.state["stage"] = "final"
    run.save()


# --------------------------------------------------------------------------
# Stage 5: finish
# --------------------------------------------------------------------------
def finish_all(run: Run, targets: list[dict], no_sync: bool) -> None:
    results = json.loads((run.dir / "final_results.json").read_text()) \
        if (run.dir / "final_results.json").exists() else {}
    manifest = load_manifest(config.MANIFEST_PATH)
    mlock = threading.Lock()
    by_id = {str(t["id"]): t for t in targets}
    model = run.state["final_model"]
    out: list[dict] = []

    stop = threading.Event()

    def one(item_id: str) -> dict | None:
        if stop.is_set():
            return None
        rec_path = run.dir / "records" / f"{item_id}.json"
        data = run.product(item_id)
        base = {"id": item_id, "name": data["name"]}
        trace = restore_trace(run, item_id, data["name"], data.get("stages"))
        if rec_path.exists():
            record = json.loads(rec_path.read_text())
        elif data.get("record"):
            record = data["record"]
        else:
            res = results.get(item_id) or {"error": "no answer from the final batch"}
            gemini_trace = {"model": model, "temperature": config.VERIFY_TEMPERATURE, "batch": True,
                            "system_prompt": verify.SYSTEM_PROMPT, "user_prompt": data.get("final_prompt"),
                            "candidate_count": len(data["finalists"]),
                            "closeups_per_candidate": data.get("closeups_per_candidate"),
                            "candidate_urls": [c["url"] for c in data["finalists"]]}
            record = None
            if "error" in res:
                gemini_trace["error"] = res["error"]
                record = gp._record(base, "error", f"final batch: {res['error']}"[:400])
            else:
                gemini_trace["raw_response_text"] = res["text"]
                gemini_trace["usage"] = res.get("usage")
                try:
                    schema = getattr(verify, data.get("final_schema") or "DetailedGeminiVerdict")
                    verdict = verify.verdict_from_parsed(schema.model_validate_json(res["text"]),
                                                         len(data["finalists"]))
                except Exception as exc:
                    gemini_trace["error"] = str(exc)[:300]
                    record = gp._record(base, "error", f"unparseable final answer: {exc}"[:400])
            if record is None:
                from dataclasses import asdict
                gemini_trace["parsed_verdict"] = asdict(verdict)
                gemini_trace["score"] = verdict.score
                trace.log_stage("gemini_verify", **gemini_trace)
                d = run.finals / item_id
                fin = gp.Finalists(
                    candidates=[Candidate(**c) for c in data["finalists"]],
                    raws=[None] * len(data["finalists"]),  # decide() downloads the pick again
                    jpegs=[(d / f"{k}.jpg").read_bytes() for k in range(len(data["finalists"]))],
                    closeups=[])
                pool = gp.Pool(data["original"], data["pack_count"], data["csv_size"], [], [])
                try:
                    record = gp.finish(base, trace, verdict, fin, pool, run.dir / "library")
                except Exception as exc:
                    record = gp._record(base, "error", f"unhandled: {exc}"[:400])
            else:
                trace.log_stage("gemini_verify", **gemini_trace)
            if is_quota_error(record):
                # Billing or quota, not this product: leave it unfinished so
                # a resume retries it, and stop the run.
                stop.set()
                return None
            trace.write()
            rec_path.write_text(json.dumps(record, indent=2))
        if not (run.dir / "traces" / f"{item_id}.json").exists():
            trace.write()

        t = by_id[item_id]
        tr = json.loads((run.dir / "traces" / f"{item_id}.json").read_text())
        new_codes = set(flagmod.assess_from_trace(record, tr).flags) if record["status"] != "error" else set()
        old_codes = ri.codes_of(t["flags"])
        outcome = ri.outcome_for(record["status"], new_codes, t["status"], old_codes)
        if outcome == "promoted" and not (run.dir / "backup" / item_id).exists() \
                and manifest.get(item_id, {}).get("status") == t["status"]:
            with mlock:
                ri.promote(item_id, record, run.dir, manifest)
        elif outcome == "kept":
            (run.dir / "library" / f"{item_id}.jpg").unlink(missing_ok=True)
        return {"id": item_id, "name": data["name"], "bucket": t["bucket"], "outcome": outcome,
                "before": {"status": t["status"], "flags": sorted(old_codes)},
                "after": {"status": record["status"], "flags": sorted(new_codes),
                          "confidence": record.get("confidence")},
                "queries": (tr.get("search") or {}).get("queries")}

    ids = [str(t["id"]) for t in targets]
    with ThreadPoolExecutor(max_workers=FINISH_WORKERS) as ex:
        for k, r in enumerate(ex.map(one, ids), 1):
            if r is not None:
                out.append(r)
            if k % 50 == 0:
                log.info("finish: %d/%d", k, len(ids))
    if stop.is_set():
        run.status(status="stopped: Gemini billing/quota", finished=len(out), total=len(ids))
        sys.exit("\nStopped: Gemini reported a billing or quota problem (credits used up, "
                 "or the spend cap reached). Fix it in AI Studio, then re-run the same "
                 f"command to continue:  .venv/bin/python batch_retry.py --run-id {run.id}")

    counts = {o: sum(r["outcome"] == o for r in out) for o in ("promoted", "proposed", "kept")}
    run.status(status="done", results=out, **counts)
    page = ri.write_compare_page(run.dir, run.id, out)
    run.state["stage"] = "done"
    run.save()
    shutil.rmtree(run.finals, ignore_errors=True)
    print(f"\n{counts['promoted']} promoted, {counts['proposed']} proposed, {counts['kept']} kept.")
    print(f"Compare before/after: {page}")
    if counts["promoted"] and not no_sync:
        ri.sync_app()


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main() -> None:
    # `kill -USR1 <pid>` prints every thread's stack to stderr: a long run
    # that stops moving can be diagnosed without stopping it.
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--buckets", default=",".join(BUCKET_ORDER))
    ap.add_argument("--ids", default=None, help="comma-separated item numbers (still must qualify)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--run-id", default=None, help="name a new run, or resume an existing one")
    ap.add_argument("--final-model", default=None, help=f"default {config.GRID_FINAL_MODEL}")
    ap.add_argument("--no-wait", action="store_true", help="advance as far as possible, then exit")
    ap.add_argument("--no-sync", action="store_true", help="skip push_to_web.py at the end")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--catalogue-file", default=str(config.DATA_DIR / "all products.xlsx"))
    args = ap.parse_args()

    run_id = args.run_id or time.strftime("batch-%Y%m%dT%H%M%SZ", time.gmtime())
    existing = (ri.RUNS_DIR / run_id / "state.json").exists()
    catalogue = {r["id"]: r for r in load_products(Path(args.catalogue_file))}

    if existing:
        run = Run(run_id)
        targets = run.state["targets"]
        log.info("resuming %s at stage %s (%d products)", run_id, run.state.get("stage"), len(targets))
    else:
        buckets = {b.strip() for b in args.buckets.split(",") if b.strip()}
        ids = {s.strip() for s in args.ids.split(",") if s.strip()} if args.ids else None
        targets = ri.select_targets(ri.fetch_candidates_from_db(), buckets, ids)
        targets = [t for t in targets if str(t["id"]) in catalogue]
        targets.sort(key=lambda t: (BUCKET_ORDER.index(t["bucket"]), str(t["id"])))
        if args.limit:
            targets = targets[: args.limit]
        by: dict[str, int] = {}
        for t in targets:
            by[t["bucket"]] = by.get(t["bucket"], 0) + 1
        model = args.final_model or config.GRID_FINAL_MODEL
        print(f"{len(targets)} product(s): " + ", ".join(f"{k} {v}" for k, v in by.items()))
        print(f"screen model {config.GRID_SCREEN_MODEL}, final model {model}; "
              f"free disk {free_bytes() / 1024**3:.1f} GB")
        if args.dry_run or not targets:
            return
        if free_bytes() < MIN_FREE_BYTES:
            sys.exit(f"only {free_bytes() / 1024**3:.1f} GB free; need {MIN_FREE_BYTES / 1024**3:.0f} GB")
        run = Run(run_id)
        run.state.update(run_id=run_id, stage="prepare", final_model=model,
                         targets=[{k: t[k] for k in ("id", "name", "status", "reason", "flags", "bucket")}
                                  for t in targets])
        run.save()

    wait = not args.no_wait
    stage = run.state.get("stage")
    if stage == "prepare":
        prepare_all(run, targets, catalogue)
        stage = run.state["stage"]
    if stage == "screen":
        if not run_round(run, "screen", config.GRID_SCREEN_MODEL, wait):
            return
        build_finals(run, [str(t["id"]) for t in targets])
        stage = run.state["stage"]
    if stage == "final":
        if not run_round(run, "final", run.state["final_model"], wait):
            return
        run.state["stage"] = stage = "finish"
        run.save()
    if stage == "finish":
        finish_all(run, targets, args.no_sync)
    elif stage == "done":
        print(f"run {run_id} is already finished: {run.dir / 'compare.html'}")


if __name__ == "__main__":
    main()
