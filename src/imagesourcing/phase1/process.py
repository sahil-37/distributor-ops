"""Download, free pre-filter, JPEG-bytes-for-vision, and normalize-to-square.

Every image lands as JPEG regardless of source format (webp/png/etc) — that's
what makes "webp downloaded instead" stop being a category of failure.
"""
from __future__ import annotations

import io
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
import urllib3
from PIL import Image, ImageChops, ImageStat, UnidentifiedImageError

from .. import config
from ..http import session
from .normalize import domain_in_set, domain_of
from .search import Candidate

DOWNLOAD_TIMEOUT_SECONDS = 15        # per read
DOWNLOAD_DEADLINE_SECONDS = 30       # whole body
DOWNLOAD_MAX_BYTES = 20 * 1024 * 1024


class ProcessError(Exception):
    pass


def prefilter(candidates: list[Candidate]) -> list[Candidate]:
    """Drop stock-agency domains only — their images are watermarked by definition.

    Nothing else is filtered here. Resolution and aspect ratio used to be gates
    and were silently killing correct products (a 200x200 "Coke Classic 12PK of
    12oz Cans" never reached the model), so every other candidate goes through
    for the model to judge visually.
    """
    kept = []
    for c in candidates:
        domain = domain_of(c.source or c.url)
        if domain_in_set(domain, config.WATERMARK_DOMAINS):
            continue
        kept.append(c)
    return kept


def download_image(candidate: Candidate) -> bytes:
    """Fetch raw image bytes. Local mock paths are read directly."""
    parsed = urlparse(candidate.url)
    if parsed.scheme in ("", "file") or Path(candidate.url).exists():
        path = Path(parsed.path if parsed.scheme == "file" else candidate.url)
        return path.read_bytes()

    # The per-read timeout alone never fires on a server that keeps trickling
    # bytes: one such CDN held a download open for 8+ minutes and stalled a
    # whole run. So the body is streamed against a total deadline and a size
    # cap as well.
    started = time.monotonic()
    try:
        with session().get(candidate.url, timeout=DOWNLOAD_TIMEOUT_SECONDS, stream=True) as resp:
            resp.raise_for_status()
            body = bytearray()
            # read1 returns whatever has arrived. iter_content waits for a full
            # chunk, so on a trickling server the deadline was never looked at.
            while chunk := resp.raw.read1(64 * 1024, decode_content=True):
                body += chunk
                if len(body) > DOWNLOAD_MAX_BYTES:
                    raise ProcessError(f"download too large for {candidate.url}")
                if time.monotonic() - started > DOWNLOAD_DEADLINE_SECONDS:
                    raise ProcessError(f"download too slow for {candidate.url}")
            return bytes(body)
    except (requests.RequestException, urllib3.exceptions.HTTPError) as exc:
        raise ProcessError(f"download failed for {candidate.url}: {exc}") from exc


def flatten_to_rgb(img: Image.Image, background=(255, 255, 255)) -> Image.Image:
    """RGB with any transparency composited onto white.

    A plain convert("RGB") drops the alpha channel and keeps whatever colour
    the invisible pixels happen to store -- usually black, sometimes junk.
    Product PNGs with a see-through background then came out as the product
    on a black square (or streaked with colour), both for the model and in
    the saved catalogue image. About 3% of candidates are such PNGs.
    """
    has_alpha = img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or (
        img.mode == "P" and "transparency" in img.info)
    if not has_alpha:
        return img if img.mode == "RGB" else img.convert("RGB")
    rgba = img.convert("RGBA")
    canvas = Image.new("RGB", rgba.size, background)
    canvas.paste(rgba, mask=rgba.getchannel("A"))
    return canvas


def to_jpeg_bytes(raw: bytes) -> bytes:
    """Convert arbitrary image bytes (webp/png/gif/etc) to in-memory JPEG bytes."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except UnidentifiedImageError as exc:
        raise ProcessError(f"unreadable image data: {exc}") from exc

    img = flatten_to_rgb(img)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=config.JPEG_QUALITY)
    return buf.getvalue()


def resize_to_square(raw: bytes, output_path: Path) -> None:
    """Fit the image onto a centered OUTPUT_SIZE x OUTPUT_SIZE white canvas, save as JPEG."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except UnidentifiedImageError as exc:
        raise ProcessError(f"unreadable image data: {exc}") from exc

    img = flatten_to_rgb(img)

    size = config.OUTPUT_SIZE
    img.thumbnail((size, size), Image.LANCZOS)

    canvas = Image.new("RGB", (size, size), config.CANVAS_BACKGROUND)
    offset = ((size - img.width) // 2, (size - img.height) // 2)
    canvas.paste(img, offset)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="JPEG", quality=config.JPEG_QUALITY)


# --------------------------------------------------------------------------
# Grid mode: trim margins and cut close-ups so labels are readable
# --------------------------------------------------------------------------
TRIM_TOLERANCE = 24     # per-channel distance from the background colour
TRIM_PAD = 0.03         # keep a little margin around the product
TRIM_MIN_GAIN = 0.90    # skip trimming when it would remove under 10% of the area
CLOSEUP_OVERLAP = 0.6   # each close-up covers 60% of the long side


BLANK_STDDEV = 3.0      # grey-level spread below this is one flat colour
BLANK_MIN_SIDE = 50     # px; tracking pixels, icons, broken thumbnails


def blank_reason(img: Image.Image) -> str | None:
    """Why this image can't show a product, or None if it can. Thresholds
    are far below real photos: the flattest product photo in a 1,189-image
    sample (a clear bag on white) has a spread of 7.4."""
    if min(img.size) < BLANK_MIN_SIDE:
        return f"too small ({img.width}x{img.height})"
    if ImageStat.Stat(img.convert("L")).stddev[0] < BLANK_STDDEV:
        return "blank (one flat colour)"
    return None


def open_rgb(jpeg_bytes: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(jpeg_bytes))
    img.load()
    return img.convert("RGB") if img.mode != "RGB" else img


MODEL_MAX_SIDE = 1024   # px; images sent to the model are capped here


def encode_jpeg(img: Image.Image, max_side: int | None = None, quality: int | None = None) -> bytes:
    """JPEG bytes, optionally shrunk so the long side is at most max_side.
    Gemini resizes every image to the same internal size anyway, so a cap
    keeps request files (batch mode inlines every image) small without
    losing what the model sees."""
    if max_side and max(img.size) > max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality or config.JPEG_QUALITY)
    return buf.getvalue()


def _background(img: Image.Image) -> tuple[int, int, int] | None:
    """The colour of the four corners, if they agree; None for busy edges
    (a shelf photo has no single background to trim)."""
    w, h = img.size
    corners = [img.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    base = corners[0]
    if all(max(abs(a - b) for a, b in zip(c, base, strict=True)) <= TRIM_TOLERANCE for c in corners):
        return base
    return None


def trim_background(img: Image.Image) -> Image.Image:
    """Crop away a plain border so the product fills the frame.

    Gemini sees every image at the same internal resolution, so a product
    sitting in the middle third of a white square is read at a third of the
    detail it could have. Photos without a uniform border are left alone.
    """
    bg = _background(img)
    if bg is None:
        return img
    diff = ImageChops.difference(img, Image.new("RGB", img.size, bg)).convert("L")
    box = diff.point(lambda p: 255 if p > TRIM_TOLERANCE else 0).getbbox()
    if not box:
        return img
    w, h = img.size
    left, top, right, bottom = box
    if (right - left) * (bottom - top) >= TRIM_MIN_GAIN * w * h:
        return img
    pad = int(TRIM_PAD * max(right - left, bottom - top))
    return img.crop((max(0, left - pad), max(0, top - pad), min(w, right + pad), min(h, bottom + pad)))


def closeups(img: Image.Image, count: int | None = None) -> list[Image.Image]:
    """Overlapping crops along the long side, e.g. top and bottom of a
    bottle. No label detection: the crops overlap, so text near the middle
    appears whole in at least one of them. They are an aid to reading, sent
    alongside the full photo, never instead of it."""
    count = config.GRID_CLOSEUPS if count is None else count
    if count <= 0:
        return []
    w, h = img.size
    tall = h >= w
    long_side = h if tall else w
    span = int(long_side * CLOSEUP_OVERLAP) if count > 1 else long_side
    step = (long_side - span) / (count - 1) if count > 1 else 0
    out = []
    for i in range(count):
        a = int(round(i * step))
        out.append(img.crop((0, a, w, a + span) if tall else (a, 0, a + span, h)))
    return out


MIN_PRODUCT_FILL = 0.5   # product's longer side vs the frame, below this is "too small"


def product_fill(img: Image.Image) -> float:
    """How much of the frame the product spans: its longer side over the
    image's, after trimming the white canvas and then the photo's own plain
    border (often a light grey card inside the canvas).

    Calibrated 2026-10-25 on images judged by eye: at 0.5 it catches 27 of 33
    photos dropped as "product too small" and fails 13 of 348 accepted ones.
    """
    w, h = img.size
    cur = img
    for _ in range(3):
        nxt = trim_background(cur)
        if nxt.size == cur.size:
            break
        cur = nxt
    return max(cur.width / w, cur.height / h)
