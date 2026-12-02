"""Grid screening: many candidate photos, judged coarsely, a few calls at a time.

Gemini shrinks every image to the same internal resolution and bills the same
~1,090 tokens for it, so four photos tiled into one image cost a quarter of
sending them separately -- and each is seen at a quarter of the detail. That
is too little to read a size or a flavour, but plenty to tell a Powerade
bottle from a Gatorade one, or a product shot from a banner or a person.

So the screen answers only that coarse question, per tile: could this be the
right brand and kind of product? It keeps anything plausible and leaves
variant, size and pack count to the final call, which sees the survivors at
full size with close-ups. A screening mistake costs little: a wrong photo let
through is rejected by the final call; the real risk is dropping the right
photo, which is why the prompt says "when unsure, keep".

Each grid is its own call with four photos and a letter printed above each,
so there is nothing for the model to mix up across photos.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from google.genai import types
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from .. import config
from . import process

log = logging.getLogger("screen")

LETTERS = "ABCD"
TILES_PER_GRID = len(LETTERS)
_LABEL_BAR = 64      # px strip above each photo for its letter
_GUTTER = 6          # grey lines between tiles


class ScreenError(Exception):
    pass


SCREEN_PROMPT = """You are pre-screening candidate photos for one row of a \
wholesale catalogue. A later step will examine the photos you keep at full \
size and decide flavour, size and pack count. Your job is only to remove \
photos that clearly cannot be this product.

Catalogue row:
- name: "{name}"
- unit_size: "{unit_size}"
- pack_count: {pack_count}

The rows are terse trade descriptions: abbreviations, truncated brand names, \
vendor codes. Read through them to the actual product.

The image is a grid of {n} photos. Each photo has a letter ({letters}) in the \
dark bar above it. For each letter, answer:
- seen: what the photo shows, in a few words (brand and product if visible).
- verdict:
  "strong"   -- the right brand and kind of product, and nothing visible
                contradicts the variant or packaging in the row.
  "possible" -- could be it: the right brand or product line, but the variant,
                packaging or brand cannot be made out at this size, or looks
                like it may differ.
  "no"       -- clearly not this product: a different brand; a different kind
                of product; no product visible (logo, banner, text card,
                barcode or shelf label, nutrition panel); or a scene where the
                product is not the subject (people, recipes, a shelf of many
                different products).

When unsure between "possible" and "no", answer "possible". Do not reject a
photo for size, pack count, background or photo quality -- those are judged
later."""


class TileVerdict(BaseModel):
    letter: str
    seen: str = Field(description="what the photo shows, a few words")
    verdict: Literal["strong", "possible", "no"]


class ScreenResult(BaseModel):
    tiles: list[TileVerdict]


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow < 10.1
        return ImageFont.load_default()


def make_grid(images: list[Image.Image], tile: int | None = None) -> Image.Image:
    """Tile up to four photos 2x2 with a lettered bar above each. Photos are
    background-trimmed and fitted, never cropped, so nothing is hidden."""
    if not 1 <= len(images) <= TILES_PER_GRID:
        raise ValueError(f"a grid holds 1-{TILES_PER_GRID} photos, got {len(images)}")
    tile = tile or config.GRID_TILE_PX
    side = 2 * tile + _GUTTER
    grid = Image.new("RGB", (side, side), (170, 170, 170))
    font = _font(int(_LABEL_BAR * 0.8))
    for k, img in enumerate(images):
        x0 = (k % 2) * (tile + _GUTTER)
        y0 = (k // 2) * (tile + _GUTTER)
        cell = Image.new("RGB", (tile, tile), (255, 255, 255))
        draw = ImageDraw.Draw(cell)
        draw.rectangle((0, 0, tile, _LABEL_BAR), fill=(20, 20, 20))
        draw.text((tile // 2, _LABEL_BAR // 2), LETTERS[k], fill=(255, 255, 255), font=font, anchor="mm")
        photo = process.trim_background(img).copy()
        photo.thumbnail((tile - 8, tile - _LABEL_BAR - 8), Image.LANCZOS)
        cell.paste(photo, ((tile - photo.width) // 2,
                           _LABEL_BAR + (tile - _LABEL_BAR - photo.height) // 2))
        grid.paste(cell, (x0, y0))
    return grid


def prompt_for(name: str, n: int, unit_size: str = "", pack_count: int = 1) -> str:
    return SCREEN_PROMPT.format(name=name, unit_size=unit_size, pack_count=pack_count,
                                n=n, letters=", ".join(LETTERS[:n]))


def verdicts_from(parsed: ScreenResult, n: int) -> dict[str, TileVerdict]:
    """{letter: verdict} for the letters actually on the grid."""
    out = {}
    for t in parsed.tiles:
        letter = t.letter.strip().upper()[:1]
        if letter in LETTERS[:n]:
            out[letter] = t
    return out


def plan_grids(count: int) -> list[list[int]]:
    """Photo indices per grid, four at a time, in search order."""
    return [list(range(i, min(i + TILES_PER_GRID, count))) for i in range(0, count, TILES_PER_GRID)]


def records_from(groups: list[list[int]], answers: list[tuple[dict | None, str | None]]) -> list[dict]:
    """Per-photo records from per-grid answers ((verdicts, None) or (None, error)).
    A failed grid keeps its photos as "possible" -- the final call still
    judges them -- and a letter left out of an answer is kept the same way."""
    records: list[dict] = []
    for g, (verdicts, err) in enumerate(answers):
        for k, idx in enumerate(groups[g]):
            letter = LETTERS[k]
            rec = {"index": idx, "grid": g, "letter": letter}
            if err:
                rec.update(verdict="possible", seen="", screen_failed=True)
            elif letter not in verdicts:
                rec.update(verdict="possible", seen="", missing_from_answer=True)
            else:
                rec.update(verdict=verdicts[letter].verdict, seen=verdicts[letter].seen)
            records.append(rec)
    records.sort(key=lambda r: r["index"])
    return records


def screen_grid(
    name: str, grid: Image.Image, n: int, unit_size: str = "", pack_count: int = 1,
) -> dict[str, TileVerdict]:
    """One call for one grid. Returns {letter: verdict} for the letters shown.
    A letter the model leaves out is treated as "possible" by the caller."""
    from .verify import _get_client, _is_retryable

    prompt = prompt_for(name, n, unit_size, pack_count)
    request_config = types.GenerateContentConfig(
        temperature=config.VERIFY_TEMPERATURE,
        response_mime_type="application/json",
        response_schema=ScreenResult,
        http_options=types.HttpOptions(timeout=config.VERIFY_TIMEOUT_MS),
    )
    last_error: Exception | None = None
    for attempt in range(config.VERIFY_MAX_ATTEMPTS):
        try:
            response = _get_client().models.generate_content(
                model=config.GRID_SCREEN_MODEL, contents=[prompt, grid], config=request_config,
            )
            if response.parsed is None:
                raise ScreenError(f"no parsed screen result: {response.text!r}"[:300])
            return verdicts_from(response.parsed, n)
        except Exception as exc:
            last_error = exc
            if not _is_retryable(exc) or attempt == config.VERIFY_MAX_ATTEMPTS - 1:
                break
            time.sleep(config.VERIFY_RETRY_BACKOFF * (2**attempt))
    raise ScreenError(f"screen request failed: {last_error}")


RANK = {"strong": 0, "possible": 1}


def screen_all(
    name: str, images: list[Image.Image], unit_size: str = "", pack_count: int = 1,
) -> list[dict]:
    """Screen every photo, grids in parallel. Returns one record per photo, in
    input order: {index, grid, letter, verdict, seen}.

    Fails open: if a grid's call fails after retries, its photos are kept as
    "possible" (and marked screen_failed) rather than silently dropped --
    the final call still judges them. If every grid fails, ScreenError is
    raised so an outage shows up as an error, not as "no match".
    """
    groups = plan_grids(len(images))

    def run(g: int):
        idxs = groups[g]
        grid = make_grid([images[i] for i in idxs])
        try:
            return screen_grid(name, grid, len(idxs), unit_size, pack_count), None
        except ScreenError as exc:
            log.warning("screen grid %d failed for %r: %s", g, name, str(exc)[:160])
            return None, str(exc)

    with ThreadPoolExecutor(max_workers=config.GRID_SCREEN_WORKERS) as pool:
        answers = list(pool.map(run, range(len(groups))))

    if groups and all(err for _, err in answers):
        raise ScreenError("every screening call failed: " + (answers[0][1] or "")[:300])
    return records_from(groups, answers)


def shortlist(records: list[dict], limit: int | None = None) -> list[int]:
    """Indices to send to the final call: "strong" before "possible", search
    order within each, at most `limit`."""
    limit = limit or config.GRID_MAX_FINALISTS
    kept = [r for r in records if r["verdict"] in RANK]
    kept.sort(key=lambda r: (RANK[r["verdict"]], r["index"]))
    return [r["index"] for r in kept[:limit]]
