"""Gemini Batch API plumbing: JSONL request files in, parsed answers out.

Batch jobs cost about half the normal price and run asynchronously -- Google
promises completion within 24 hours, usually much sooner. Requests go in a
JSONL file, one {"key", "request"} per line, where request is the same JSON a
normal generateContent call takes. Images ride inline as base64, so request
files are large; they are split at MAX_FILE_BYTES to stay well under the
2 GB upload limit.

Keys are ours ("<item id>|<grid>" etc.) and come back on every result line,
so results never depend on order.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path
from typing import Any

from google.genai import _transformers as gt
from google.genai import types
from pydantic import BaseModel

from .phase1.verify import _get_client

log = logging.getLogger("batch_gemini")

MAX_FILE_BYTES = 1_500_000_000
DONE_STATES = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}


def text_part(text: str) -> dict:
    return {"text": text}


def image_part(jpeg: bytes) -> dict:
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}


_schema_cache: dict[type, dict] = {}


def schema_for(model: type[BaseModel]) -> dict:
    """The response_schema JSON for a pydantic model, converted the same way
    the SDK converts it for a normal call."""
    if model not in _schema_cache:
        _schema_cache[model] = gt.t_schema(_get_client(), model).model_dump(mode="json", exclude_none=True)
    return _schema_cache[model]


def build_request(parts: list[dict], schema: type[BaseModel], system: str | None = None,
                  temperature: float = 0.0) -> dict:
    req: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generation_config": {
            "temperature": temperature,
            "response_mime_type": "application/json",
            "response_schema": schema_for(schema),
        },
    }
    if system:
        req["system_instruction"] = {"parts": [{"text": system}]}
    return req


class JsonlWriter:
    """Append requests, rolling over to a new file past MAX_FILE_BYTES.
    Re-opening an existing set appends nothing twice: callers check
    `keys` before writing."""

    def __init__(self, directory: Path, prefix: str, max_bytes: int = MAX_FILE_BYTES):
        self.dir, self.prefix, self.max_bytes = directory, prefix, max_bytes
        self.dir.mkdir(parents=True, exist_ok=True)
        self.files = sorted(self.dir.glob(f"{prefix}-*.jsonl"))
        self.keys: set[str] = set()
        for f in self.files:
            with f.open() as fh:
                for line in fh:
                    self.keys.add(json.loads(line)["key"])
        if not self.files:
            self.files.append(self.dir / f"{prefix}-000.jsonl")

    def add(self, key: str, request: dict) -> None:
        if key in self.keys:
            return
        line = json.dumps({"key": key, "request": request}) + "\n"
        cur = self.files[-1]
        if cur.exists() and cur.stat().st_size + len(line) > self.max_bytes:
            cur = self.dir / f"{self.prefix}-{len(self.files):03d}.jsonl"
            self.files.append(cur)
        with cur.open("a") as fh:
            fh.write(line)
        self.keys.add(key)


def submit(path: Path, model: str, display_name: str) -> str:
    """Upload one JSONL file and start a batch job on it. Returns the job name."""
    client = _get_client()
    uploaded = client.files.upload(
        file=str(path), config=types.UploadFileConfig(display_name=display_name, mime_type="jsonl"))
    job = client.batches.create(model=model, src=uploaded.name,
                                config=types.CreateBatchJobConfig(display_name=display_name))
    log.info("submitted %s (%s) as %s", path.name, model, job.name)
    return job.name


def state(job_name: str) -> types.BatchJob:
    return _get_client().batches.get(name=job_name)


def wait(job_names: list[str], poll_seconds: int = 60, on_poll=None) -> dict[str, str]:
    """Block until every job is finished. Returns {job name: final state}."""
    states: dict[str, str] = {}
    while True:
        for name in job_names:
            if states.get(name) in DONE_STATES:
                continue
            try:
                states[name] = state(name).state.name
            except Exception as exc:  # a failed poll is not a failed job
                log.warning("poll failed for %s: %s", name, str(exc)[:120])
        if on_poll:
            on_poll(states)
        if all(states.get(n) in DONE_STATES for n in job_names):
            return states
        time.sleep(poll_seconds)


def results(job_name: str) -> dict[str, dict]:
    """{key: {"text": ...} | {"error": ...}} for a finished job."""
    client = _get_client()
    job = state(job_name)
    if job.state.name != "JOB_STATE_SUCCEEDED":
        raise RuntimeError(f"{job_name} ended {job.state.name}: {job.error}")
    raw = client.files.download(file=job.dest.file_name)
    out: dict[str, dict] = {}
    for line in raw.decode().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        key = row.get("key")
        if "error" in row and row["error"]:
            out[key] = {"error": json.dumps(row["error"])[:500]}
            continue
        resp = row.get("response") or {}
        try:
            parts = resp["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            out[key] = {"text": text, "usage": resp.get("usageMetadata") or resp.get("usage_metadata")}
        except (KeyError, IndexError, TypeError):
            out[key] = {"error": f"no answer in response: {json.dumps(resp)[:300]}"}
    return out
