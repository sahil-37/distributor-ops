"""Catalogue shorthand -> retail-style image-search queries, via a text model.

Used only by the second-attempt pass (resource_issues.py). The first pass
searches the deterministic query from normalize.py, which keeps the row's own
wording: "AJAX DISH CASE 12.6 OZ GRAPEFRUIT". That works for most rows, but
the products left without a good image are disproportionately the ones whose
shorthand a search engine can't read: truncated brands, abbreviations, trade
words like CASE or PEG, sizes written the way no retailer writes them.

The model is asked to decode the row into what a shopper would type, and is
told why the first attempt fell short so it can aim the new queries at the
gap -- a pack shot when the first pick showed one loose unit, the exact
variant when every candidate was a sibling flavour.

Never a single point of failure: any error, or nothing usable back, yields an
empty list and the caller searches with the plain query alone, exactly as the
first pass did.
"""
from __future__ import annotations

import logging
import re

from google.genai import types
from pydantic import BaseModel, Field

from .. import config

log = logging.getLogger("query_enhance")

SYSTEM_PROMPT = """You turn terse wholesale-catalogue rows into Google Images \
search queries that will find official product photos of exactly that item.

Catalogue rows are written by warehouse staff, not shoppers: abbreviations \
(BTL, CT, PK, ASST, LG, REG), truncated or misspelt brand names, trade words \
that never appear on a retail listing (CASE, PEG, BX, DSPLY, "2/$1"), vendor \
codes, and sizes written without spaces ("12.6OZ", "1L"). Decode the row into \
the product as a retailer would list it: brand, product line, variant \
(flavour, scent, colour, strength), and size spelled out the way packaging \
prints it ("12.6 fl oz", "1 liter", "200 count").

Rules:
- Never change or guess the variant. If the row says GRAPEFRUIT, every query
  says grapefruit. If the row gives no variant, do not add one.
- Do not add details the row does not imply. A plausible-sounding wrong size
  or flavour is worse than leaving it out.
- Drop vendor codes, price tags ("$2.89", "2/$1") and bookkeeping marks.
- Keep each query short: 4 to 10 words.
- Make the queries meaningfully different from each other and from the plain
  query, e.g. one with the full brand name expanded, one phrased the way a
  retailer titles the listing.

Use the previous attempt's outcome to aim the queries:
- "single unit shown for a multipack row": include one query for the pack or
  case as sold (e.g. "12 pack", "case of 24", "box of 36").
- "pack shown for a single-unit row": include one query for the single item.
- no match because candidates were a different variant: put the exact
  variant wording first.
- no match or no results at all: the brand or product name was probably
  unreadable to the search engine -- expand it to its full retail name."""

USER_PROMPT = """Catalogue row:
- description: "{name}"
- unit size column: "{unit_size}"
- pack count: {pack_count}

Plain query already searched: "{base_query}"

Previous attempt: {previous}

Return up to {n} new queries."""


class EnhancedQueries(BaseModel):
    """What the row means, then the queries. Asking for the decoding first
    makes the model commit to an interpretation before writing queries, and
    puts that interpretation in the trace for anyone checking its work."""
    brand: str = Field(description="full brand name, or empty if unknown")
    product: str = Field(description="what the item is, in plain words")
    variant: str = Field(description="flavour/scent/colour/strength from the row, or empty")
    size: str = Field(description="unit size as a retailer would print it, or empty")
    queries: list[str]


_WS_RE = re.compile(r"\s+")


def _clean(queries: list[str], base_query: str, limit: int) -> list[str]:
    """Strip, drop empties and anything equal to the base query or each other
    (case-insensitive), and cap the count."""
    seen = {_WS_RE.sub(" ", base_query).strip().lower()}
    out: list[str] = []
    for q in queries:
        q = _WS_RE.sub(" ", str(q or "")).strip().strip('"')
        key = q.lower()
        if not q or key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) >= limit:
            break
    return out


def describe_previous(prior: dict | None) -> str:
    """One line on how the first attempt went, for the prompt."""
    if not prior:
        return "none"
    status = prior.get("status") or "unknown"
    parts = [f"status {status}"]
    labels = [f.get("label") for f in (prior.get("flags") or []) if isinstance(f, dict)]
    if labels:
        parts.append("flags: " + "; ".join(lbl for lbl in labels if lbl))
    reason = (prior.get("reason") or "").strip()
    if reason:
        parts.append(f"model's reason: {reason[:300]}")
    return " | ".join(parts)


def enhance_queries(
    name: str,
    base_query: str,
    unit_size: str = "",
    pack_count: int = 1,
    prior: dict | None = None,
    max_new: int | None = None,
    trace_out: dict | None = None,
) -> list[str]:
    """Up to `max_new` extra queries for this row, or [] on any failure."""
    max_new = max_new if max_new is not None else config.ENHANCED_MAX_QUERIES - 1
    if max_new <= 0:
        return []

    user_prompt = USER_PROMPT.format(
        name=name, unit_size=unit_size, pack_count=pack_count,
        base_query=base_query, previous=describe_previous(prior), n=max_new,
    )
    if trace_out is not None:
        trace_out["model"] = config.QUERY_ENHANCER_MODEL
        trace_out["user_prompt"] = user_prompt

    try:
        # Reuses verify's client: same key, same module-level singleton.
        from .verify import _get_client

        response = _get_client().models.generate_content(
            model=config.QUERY_ENHANCER_MODEL,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=EnhancedQueries,
                http_options=types.HttpOptions(timeout=config.VERIFY_TIMEOUT_MS),
            ),
        )
        parsed = response.parsed
        if parsed is None:
            raise ValueError(f"no parsed response: {response.text!r}"[:300])
    except Exception as exc:  # any failure falls back to the plain query
        log.warning("query enhancer failed for %r: %s", name, str(exc).split("\n")[0][:160])
        if trace_out is not None:
            trace_out["error"] = str(exc)[:500]
        return []

    queries = _clean(parsed.queries, base_query, max_new)
    if trace_out is not None:
        trace_out["decoded"] = {
            "brand": parsed.brand, "product": parsed.product,
            "variant": parsed.variant, "size": parsed.size,
        }
        trace_out["queries"] = queries
    return queries
