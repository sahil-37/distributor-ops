"""Grid mode: screen many photos cheaply, then judge a few closely.

Per product:
  1. queries   plain query + up to GRID_MAX_QUERIES-1 from the query enhancer
  2. search    merged, de-duplicated, up to GRID_MAX_CANDIDATES photos
  3. download  in parallel; failures and blank images drop out
  4. screen    2x2 lettered grids, one small call each, "could this be it?"
  5. shortlist "strong" before "possible", at most GRID_MAX_FINALISTS
  6. final     the finalists, background-trimmed, each with enlarged
               close-ups, judged with the full rubric
  7. gate      the same deterministic pack/size re-check as every run
  8. confirm   the pick alone, falling back to the next finalist
  9. decide    the same thresholds, tier ceilings and saving as every run

The steps are separate functions so two drivers share them: the normal one
here (process_product_grid, one product at a time) and batch_retry.py, which
sends steps 4 and 6 for every product through the Gemini Batch API.

The trace keeps the usual stage names (gemini_verify's observations line up
with the finalists, in order), so flags, the review app and push_to_web read
a grid-mode result exactly like any other.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from . import config
from .phase1 import gate, process, query_enhance, screen, search, verify
from .phase1.normalize import normalize_name
from .pipeline import _confirm_choice, decide
from .tracelog import Trace

log = logging.getLogger("grid_pipeline")


@dataclass
class Pool:
    """A product's usable candidates after search, download and blank filter."""
    original: str           # the catalogue name as the rubric sees it
    pack_count: int
    unit_size: str
    candidates: list[search.Candidate]
    images: list[Image.Image]


@dataclass
class Finalists:
    candidates: list[search.Candidate]
    raws: list[bytes]       # bytes the catalogue image is saved from
    jpegs: list[bytes]      # trimmed full photos, as sent
    closeups: list[list[bytes]]


def _record(base: dict, status: str, reason: str) -> dict[str, Any]:
    return {**base, "status": status, "confidence": 0.0, "source": "", "image": "", "reason": reason}


def download_all(candidates: list[search.Candidate]) -> list[tuple[search.Candidate, bytes, bytes] | dict]:
    """(candidate, raw, jpeg) per success, or {"url", "error"} per failure,
    in input order."""
    def fetch(c: search.Candidate):
        try:
            raw = process.download_image(c)
            return c, raw, process.to_jpeg_bytes(raw)
        except process.ProcessError as exc:
            return {"url": c.url, "error": str(exc)[:300]}

    with ThreadPoolExecutor(max_workers=config.GRID_DOWNLOAD_WORKERS) as pool:
        return list(pool.map(fetch, candidates))


def prepare(
    base: dict, csv_pack: str, csv_size: str, trace: Trace,
    prior: dict[str, Any] | None = None, queries_override: list[str] | None = None,
) -> Pool | dict[str, Any]:
    """Steps 1-3. Returns the candidate pool, or a finished record when the
    product ends here (search error, no results, nothing downloadable)."""
    name = base["name"]
    pack_count = int(csv_pack) if csv_pack.isdigit() else 1
    product = normalize_name(name, pack_count=csv_pack, unit_size=csv_size)
    trace.log_stage(
        "normalize", original=product.original, query=product.query,
        catalogue_unit_size=csv_size, catalogue_pack_count=pack_count,
        sizes=product.sizes, packs=product.packs, tokens=product.tokens,
    )

    if queries_override is not None:
        queries = list(queries_override)
        trace.log_stage("query_enhance", override=True, queries=queries)
    else:
        enhancer_trace: dict[str, Any] = {}
        queries = [product.query] + query_enhance.enhance_queries(
            name, product.query, unit_size=csv_size, pack_count=pack_count,
            prior=prior, max_new=config.GRID_MAX_QUERIES - 1, trace_out=enhancer_trace,
        )
        trace.log_stage("query_enhance", **enhancer_trace)

    query_errors: list[str] = []
    try:
        candidates, hits = search.get_candidates_multi(
            queries, per_query=config.GRID_PER_QUERY, limit=config.GRID_MAX_CANDIDATES,
            errors_out=query_errors)
    except search.SearchError as exc:
        trace.log_stage("search", error=str(exc))
        return _record(base, "error", str(exc))
    trace.log_stage(
        "search", query=product.query, queries=queries, hits_per_query=hits,
        query_errors=query_errors, candidate_count=len(candidates),
        candidates=[{"url": c.url, "source": c.source, "width": c.width,
                     "height": c.height, "title": c.title} for c in candidates],
    )
    if not candidates:
        return _record(base, "no_candidates", "no search results")

    filtered = process.prefilter(candidates)
    trace.log_stage("prefilter", kept_count=len(filtered),
                    dropped_count=len(candidates) - len(filtered),
                    kept_urls=[c.url for c in filtered])
    if not filtered:
        return _record(base, "no_candidates", "all candidates filtered (stock-agency domain)")

    fetched = download_all(filtered)
    kept: list[tuple[search.Candidate, Image.Image]] = []
    blank = []
    for f in fetched:
        if not isinstance(f, tuple):
            continue
        img = process.open_rgb(f[2])
        why = process.blank_reason(img)
        if why:
            blank.append({"url": f[0].url, "reason": why})
        else:
            kept.append((f[0], img))
    trace.log_stage("download", downloaded_count=len(kept) + len(blank),
                    failed=[f for f in fetched if isinstance(f, dict)], blank=blank)
    if not kept:
        return _record(base, "no_match", "no usable candidate images")
    return Pool(product.original, pack_count, csv_size,
                [c for c, _ in kept], [img for _, img in kept])


def log_screen(trace: Trace, pool_urls: list[str], records: list[dict], finalists: list[int]) -> None:
    trace.log_stage(
        "screen",
        grids=len(screen.plan_grids(len(pool_urls))),
        tiles=[{**r, "url": pool_urls[r["index"]]} for r in records],
        kept=sum(r["verdict"] != "no" for r in records),
        finalists=[pool_urls[i] for i in finalists],
    )


def finalist_payload(cands: list[search.Candidate], raws: list[bytes],
                     images: list[Image.Image]) -> Finalists:
    """Trimmed full photos and their close-ups, capped for the model."""
    trimmed = [process.trim_background(img) for img in images]
    cap = process.MODEL_MAX_SIDE
    return Finalists(
        candidates=cands, raws=raws,
        jpegs=[process.encode_jpeg(t, max_side=cap) for t in trimmed],
        closeups=[[process.encode_jpeg(c, max_side=cap) for c in process.closeups(t)] for t in trimmed],
    )


def finish(base: dict, trace: Trace, verdict: verify.Verdict, fin: Finalists, pool: Pool,
           library_dir: Path | None) -> dict[str, Any]:
    """Steps 7-9: gate, single-photo confirmation, decision."""
    gate.apply(verdict, unit_size=pool.unit_size, pack_count=pool.pack_count)
    trace.log_stage("deterministic_gate", overridden=verdict.overridden,
                    override_reason=verdict.override_reason,
                    best_index_after_gate=verdict.best_index)
    if verdict.best_index is not None:
        try:
            _confirm_choice(verdict, fin.jpegs, pool.original, pool.unit_size, pool.pack_count, trace)
        except verify.VerifyError as exc:
            return _record(base, "error", str(exc))
    if verdict.best_index is None:
        return decide(base, verdict, None, trace, library_dir)
    return decide(base, verdict, fin.candidates[verdict.best_index], trace, library_dir,
                  raw=fin.raws[verdict.best_index])


def process_product_grid(
    item_id: str,
    name: str,
    csv_pack: str = "",
    csv_size: str = "",
    prior: dict[str, Any] | None = None,
    library_dir: Path | None = None,
    traces_dir: Path | None = None,
    final_model: str | None = None,
    queries_override: list[str] | None = None,
    verbose: bool = False,
    on_stage: Callable[[str, dict], None] | None = None,
) -> dict[str, Any]:
    """Grid mode, one product, normal (non-batch) calls. Real runs only.

    queries_override skips the enhancer and searches exactly these queries --
    used by compare_methods.py so two methods see the same search results."""
    base = {"id": item_id, "name": name}
    trace = Trace(item_id, name, verbose=verbose, traces_dir=traces_dir, on_stage=on_stage)
    model = final_model or config.GRID_FINAL_MODEL
    trace.log_stage("method", method="grid", final_model=model)
    try:
        pool = prepare(base, csv_pack, csv_size, trace, prior, queries_override)
        if not isinstance(pool, Pool):
            return pool

        try:
            records = screen.screen_all(pool.original, pool.images, pool.unit_size, pool.pack_count)
        except screen.ScreenError as exc:
            trace.log_stage("screen", error=str(exc))
            return _record(base, "error", str(exc))
        finalists = screen.shortlist(records)
        log_screen(trace, [c.url for c in pool.candidates], records, finalists)
        if not finalists:
            reason = "screen: no photo looked like this product"
            trace.log_stage("decision", status="no_match", reason=reason)
            return _record(base, "no_match", reason)

        imgs = [pool.images[i] for i in finalists]
        fin = finalist_payload([pool.candidates[i] for i in finalists],
                               [process.encode_jpeg(im) for im in imgs], imgs)

        gemini_trace: dict[str, Any] = {}
        try:
            verdict = verify.select_best(
                pool.original, fin.jpegs, unit_size=pool.unit_size, pack_count=pool.pack_count,
                trace_out=gemini_trace, closeups=fin.closeups, model=model)
        except verify.VerifyError as exc:
            trace.log_stage("gemini_verify", **gemini_trace)
            return _record(base, "error", str(exc))
        gemini_trace["candidate_urls"] = [c.url for c in fin.candidates]
        trace.log_stage("gemini_verify", **gemini_trace)

        return finish(base, trace, verdict, fin, pool, library_dir)
    finally:
        trace.write()
