"""Make shareable sample invoices: replace identifying text, then prove it worked.

    python scripts/excise/redact_samples.py TERMS.json OUT_DIR invoice.pdf [...]

TERMS.json is kept **outside** the repository, because it lists exactly what
is being hidden:

    {
      "phrases":   {"ACME WHOLESALE INC": "SAMPLE WHOLESALE INC", ...},
      "numbers":   {"1234567890": "7777777777", ...},
      "forbidden": ["ACME", "1234567890", ...],
      "money":     {"seed": 1, "min": 0.8, "max": 0.95}
    }

- `phrases` are matched as text anywhere on the page; `numbers` only as whole
  numbers, so an account number is never matched inside a longer figure.
  Numbers are replaced in file names too. Every reference number that could
  tie a document to its buyer (invoice, order, purchase-order, bill of
  lading) belongs in `numbers`, with a made-up value of the same length.
- With `money`, every amount is multiplied by a random factor drawn once per
  invoice (a credit memo shares the factor of the invoice it cancels), so the
  figures are not real prices but a document still adds up to within a cent.
  Percentages, quantities and weights are left alone.
- The original text is removed from the PDF (true redaction, not a box drawn
  over it) and the replacement is written in its place, so the samples read
  like real invoices. Document metadata is cleared.

Then every output is checked, and the run fails if any check does:

1. no `forbidden` term survives in the page text, the decompressed PDF
   objects, the metadata or the file name;
2. with the substitutions applied, the original and the redacted file hold
   exactly the same words, so nothing else was removed and every
   replacement was written;
3. the extractor reads the same vendor, dates, cigarette count and
   credit-memo markers from the redacted file as from the original, and the
   invoice numbers it reads are the made-up ones, so redaction has not
   touched anything else the parser relies on.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

import pymupdf

from excise import invoices as inv


def _span_style(page: pymupdf.Page, rect: pymupdf.Rect) -> tuple[str, float]:
    """Font family and size of the text under `rect`, to match the original."""
    for block in page.get_text("dict", clip=rect)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if span["text"].strip():
                    name = span["font"].lower()
                    bold = "bold" in name
                    if "cour" in name:
                        family = "cobo" if bold else "cour"
                    elif "times" in name:
                        family = "tibo" if bold else "tiro"
                    else:
                        family = "hebo" if bold else "helv"
                    return family, span["size"]
    return "helv", max(rect.height * 0.8, 6)


def _number_hits(page: pymupdf.Page, number: str) -> list[pymupdf.Rect]:
    """Rects of `number` where it stands alone, never inside a longer number."""
    pattern = re.compile(rf"(?<!\d){re.escape(number)}(?!\d)")
    hits = []
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        if pattern.search(word.replace(",", "")):
            # The clip box can reach into the next line when lines are packed
            # tightly, so keep only hits on this word's own line and span.
            hits += [
                h
                for h in page.search_for(number, clip=pymupdf.Rect(x0, y0, x1, y1))
                if abs(h.y0 - y0) < 1 and h.x0 >= x0 - 0.5 and h.x1 <= x1 + 0.5
            ]
    return hits


def _merge(rects: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """One match can come back as several rects, one per text span (a phrase
    printed as "ACME" + "WHOLESALE INC"). Join pieces that sit side by side on
    the same line, so the replacement is written once."""
    out: list[pymupdf.Rect] = []
    for r in sorted(rects, key=lambda r: (round(r.y0), r.x0)):
        last = out[-1] if out else None
        if last and abs(last.y0 - r.y0) < 1.5 and -1 <= r.x0 - last.x1 < 4:
            out[-1] = last | r
        else:
            out.append(pymupdf.Rect(r))
    return out


def _core(rect: pymupdf.Rect) -> pymupdf.Rect:
    """The middle band of a line of text. Text boxes are taller than the line
    spacing, so a full-height box also covers the edges of the lines above and
    below, and redaction removes every glyph it touches. The middle band
    touches only this line."""
    pad = rect.height * 0.25
    return pymupdf.Rect(rect.x0 + 0.3, rect.y0 + pad, rect.x1 - 0.3, rect.y1 - pad)


# An amount as the vendors print it: "1,234.56-", "$40.00", "-12.34", and the
# per-carton forms "MA6.00-Ctn" and "30.00/CAR".
MONEY = re.compile(r"^(MA)?(\$?)(-?)(\d{1,3}(?:,\d{3})*\.\d{2})(-?)(/CAR|-Ctn)?$")


def money_factor(terms: dict, key: str) -> float | None:
    cfg = terms.get("money")
    if not cfg:
        return None
    return random.Random(f"{cfg['seed']}:{key}").uniform(cfg["min"], cfg["max"])


def _money_words(page: pymupdf.Page, factor: float) -> list[tuple[pymupdf.Rect, str, str]]:
    """(rect, original, replacement) for every amount on the page.

    Two-decimal figures are also used for quantities ("4.00" cases), thousands
    of cigarettes ("18.00") and percentages ("2.30", "2.00- %"). An amount is
    one that is signed, has a currency or per-carton mark, has a thousands
    separator, or is 100 or more; a figure with a % beside it never is."""
    words = page.get_text("words")
    out = []
    for x0, y0, x1, y1, word, *_ in words:
        m = MONEY.match(word)
        if not m:
            continue
        prefix, dollar, lead, digits, trail, suffix = (g or "" for g in m.groups())
        value = float(digits.replace(",", ""))
        if not (prefix or suffix or dollar or lead or trail or "," in digits or value >= 100):
            continue
        percent = any(
            w[4].startswith("%") and abs(w[1] - y0) < 2 and 0 <= w[0] - x1 < 8 for w in words
        )
        if percent:
            continue
        new = f"{prefix}{dollar}{lead}{value * factor:,.2f}{trail}{suffix}"
        out.append((pymupdf.Rect(x0, y0, x1, y1), word, new))
    return out


_HEX_TJ = re.compile(rb"<([0-9A-Fa-f\s]*)>(\s*Tj)")


def _swap_in_stream(
    doc: pymupdf.Document, page: pymupdf.Page, terms: dict, tokens: dict[str, str]
) -> None:
    """Replace same-length numbers and phrases inside the page's own text
    strings. The parser reads some fields in content-stream order ("Invoice
    No. / Date: 92000001 07/02/2026"), and a redacted-then-rewritten value is
    appended at the end of the stream, out of that order. Editing the string
    in place keeps order, font and position; digits are all one width in
    these fonts. Anything not found whole in one string is left for the
    redaction pass. `tokens` are whole words (amounts) to swap the same way."""
    subs = (
        [(re.compile(rf"(?<!\S){re.escape(k)}(?!\S)"), v) for k, v in tokens.items()]
        + [
            (re.compile(rf"(?<!\d){re.escape(k)}(?!\d)"), v)
            for k, v in terms["numbers"].items()
            if len(k) == len(v)
        ]
        + [(re.compile(re.escape(k)), v) for k, v in terms["phrases"].items() if len(k) == len(v)]
    )

    def edit(m: re.Match) -> bytes:
        text = bytes.fromhex(m.group(1).decode()).decode("latin-1")
        new = text
        for pat, repl in subs:
            new = pat.sub(repl, new)
        if new == text:
            return m.group(0)
        return b"<" + new.encode("latin-1").hex().upper().encode() + b">" + m.group(2)

    for xref in page.get_contents():
        data = doc.xref_stream(xref)
        new = _HEX_TJ.sub(edit, data)
        if new != data:
            doc.update_stream(xref, new)


def redact(src: Path, dest: Path, terms: dict) -> list[tuple[str, str]]:
    """Write the redacted copy; returns the amounts changed, (old, new)."""
    record = inv.extract(str(src))
    factor = money_factor(terms, record.cancels or record.invoice_no or src.name)
    swaps: list[tuple[str, str]] = []
    doc = pymupdf.open(src)
    for page in doc:
        amounts = _money_words(page, factor) if factor else []
        # Same-length amounts are swapped in place too (one is printed right
        # on a ruled line of underscores, which redaction would cut), but only
        # where every copy of that word on the page is an amount.
        words = Counter(w[4] for w in page.get_text("words"))
        found = Counter(old for _, old, _ in amounts)
        inline = {
            old: new for _, old, new in amounts if len(old) == len(new) and words[old] == found[old]
        }
        _swap_in_stream(doc, page, terms, inline)
        now = {(round(w[0]), round(w[1])): w[4] for w in page.get_text("words")}
        taken: list[pymupdf.Rect] = []
        jobs = []
        # Longest phrase first, so "ACME WHOLESALE INC" wins over "ACME WHOLESALE".
        for phrase in sorted(terms["phrases"], key=len, reverse=True):
            for rect in _merge(page.search_for(phrase)):
                if not any(_core(rect).intersects(t) for t in taken):
                    taken.append(_core(rect))
                    jobs.append((rect, terms["phrases"][phrase]))
        for number, repl in terms["numbers"].items():
            for rect in _number_hits(page, number):
                if not any(_core(rect).intersects(t) for t in taken):
                    taken.append(_core(rect))
                    jobs.append((rect, repl))
        right = set()
        for rect, old, new in amounts:
            swaps.append((old, new))
            if now.get((round(rect.x0), round(rect.y0))) == new:
                continue  # already swapped in place
            if not any(_core(rect).intersects(t) for t in taken):
                taken.append(_core(rect))
                jobs.append((rect, new))
                right.add(len(jobs) - 1)
        # Read the original style before anything is removed, redact everything
        # in one pass, then write each replacement on the original baseline.
        styled = [(rect, repl, *_span_style(page, rect)) for rect, repl in jobs]
        for rect, *_ in styled:
            page.add_redact_annot(_core(rect), fill=(1, 1, 1))
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        )
        for i, (rect, repl, family, size) in enumerate(styled):
            # Never wider than what it replaces, so it cannot run into the
            # next word on the line.
            width = pymupdf.get_text_length(repl, fontname=family, fontsize=size)
            if width > rect.width:
                size *= rect.width / width
                width = rect.width
            # Amounts sit in right-aligned columns.
            x = rect.x1 - width if i in right else rect.x0
            baseline = pymupdf.Point(x, rect.y1 - 0.22 * size)
            page.insert_text(baseline, repl, fontname=family, fontsize=size, color=(0, 0, 0))
    doc.set_metadata({})
    doc.del_xml_metadata()
    doc.save(dest, garbage=4, deflate=True, clean=True)
    doc.close()
    return swaps


def leaks(path: Path, forbidden: list[str]) -> list[str]:
    """Every place a forbidden term still appears."""
    found = []
    pats = [re.compile(rf"(?<![0-9A-Za-z]){re.escape(t)}(?![0-9A-Za-z])", re.I) for t in forbidden]
    doc = pymupdf.open(path)
    sources = {"name": path.name, "metadata": json.dumps(doc.metadata)}
    sources["text"] = "\n".join(p.get_text() for p in doc)
    raw = []
    for xref in range(1, doc.xref_length()):
        raw.append(doc.xref_object(xref, compressed=False))
        if doc.xref_is_stream(xref):
            data = doc.xref_stream(xref) or b""
            raw.append(data.decode("latin-1"))
    sources["pdf objects"] = "\n".join(raw)
    doc.close()
    for where, text in sources.items():
        for term, pat in zip(forbidden, pats, strict=True):
            if pat.search(text):
                found.append(f"{term!r} in {where}")
    return found


def lost_or_extra_words(
    src: Path, dest: Path, terms: dict, swaps: list[tuple[str, str]] = ()
) -> list[str]:
    """Words that differ between the original (with the substitutions and
    the amount `swaps` applied) and the redacted file. Empty means redaction
    removed nothing else and wrote every replacement."""

    def words(path: Path, substitute: bool) -> Counter:
        doc = pymupdf.open(path)
        text = "\n".join(p.get_text() for p in doc)
        doc.close()
        if substitute:
            for phrase in sorted(terms["phrases"], key=len, reverse=True):
                text = text.replace(phrase, terms["phrases"][phrase])
            for number, repl in terms["numbers"].items():
                text = re.sub(rf"(?<!\d){re.escape(number)}(?!\d)", repl, text)
        # A replacement can extract as its own word where the original was
        # glued to its label ("License#:1234"), so split replacements out.
        for repl in list(terms["phrases"].values()) + list(terms["numbers"].values()):
            text = text.replace(repl, f" {repl} ")
        return Counter(text.split())

    want, got = words(src, True), words(dest, False)
    for old, new in swaps:
        want[old] -= 1
        want[new] += 1
    want = +want
    return [f"missing {w!r} x{n}" for w, n in (want - got).items()] + [
        f"unexpected {w!r} x{n}" for w, n in (got - want).items()
    ]


def fingerprint(path: Path, numbers: dict[str, str] | None = None) -> tuple:
    """What the parser reads; with `numbers`, as it should read after the
    reference numbers are replaced."""
    r = inv.extract(str(path))
    numbers = numbers or {}
    return (
        r.vendor,
        numbers.get(r.invoice_no, r.invoice_no),
        r.invoice_date,
        r.received_date,
        r.cigarettes,
        r.is_credit,
        numbers.get(r.cancels, r.cancels),
        r.no_cigarettes,
        r.pages,
        sorted(r.sources),
    )


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    terms = json.loads(Path(argv[0]).read_text())
    out_dir = Path(argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for src in map(Path, argv[2:]):
        name = src.name
        for number, repl in terms["numbers"].items():
            name = name.replace(number, repl)
        dest = out_dir / name
        tmp = out_dir / f".tmp-{name}"
        swaps = redact(src, tmp, terms)
        problems = leaks(tmp, terms["forbidden"])
        problems += lost_or_extra_words(src, tmp, terms, swaps)
        before, after = fingerprint(src, terms["numbers"]), fingerprint(tmp)
        if before != after:
            problems.append(f"extraction changed: {before} -> {after}")
        if problems:
            failures += 1
            tmp.unlink()
            print(f"FAIL {src.name}")
            for p in problems:
                print(f"     {p}")
        else:
            shutil.move(tmp, dest)
            print(f"ok   {dest.name}  ({len(swaps)} amounts)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
