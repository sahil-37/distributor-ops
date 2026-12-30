"""Decide which extracted invoices belong on this month's return.

Extraction reads what an invoice says; this decides what to do with it. The
CLI report and the review API both call `review()`, so they can never
disagree about what gets filed.

An invoice is filed only when nothing below applies, checked in this order:

- **credit**: a credit memo. It prints positive quantities exactly like a
  purchase, so it is recognised by its markers and never filed.
- **reversed**: the original invoice a credit memo cancels. The pair nets to
  zero, so the original is set aside too.
- **excluded**: no cigarettes on it (a minimum-order fee, or other tobacco
  products billed by weight).
- **duplicate**: the same vendor and invoice number as a file already seen.
- **review**: a field could not be read. Never guessed at.
- **outside**: a filed date (invoice or received) is in another month, so it
  belongs to that month's return.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .invoices import Extracted, check_month_boundary

STATUS_LABELS = {
    "ok": "Included",
    "credit": "Credit memo",
    "reversed": "Reversed by credit",
    "excluded": "No cigarettes",
    "duplicate": "Duplicate",
    "review": "Needs review",
    "outside": "Other month",
}


@dataclass
class Reviewed:
    record: Extracted
    status: str
    duplicate_of: str | None = None
    # Why a date on this invoice sits outside the filing month, if one does.
    # With status "outside" it is the reason the invoice was left out;
    # otherwise it is information only (e.g. an order date in the prior month).
    month_note: str | None = None

    @property
    def included(self) -> bool:
        return self.status == "ok"


def guess_month(records: list[Extracted]) -> int | None:
    """The most common received month across a batch, when none is given."""
    months = Counter(r.received_date.month for r in records if r.received_date)
    return months.most_common(1)[0][0] if months else None


def _status(rec: Extracted, cancelled: set[str], duplicate_of: str | None) -> str:
    if rec.is_credit:
        return "credit"
    if str(rec.invoice_no) in cancelled:
        return "reversed"
    if rec.no_cigarettes:
        return "excluded"
    if duplicate_of:
        return "duplicate"
    if not rec.ok:
        return "review"
    return "ok"


def review(records: list[Extracted], month: int | None) -> list[Reviewed]:
    """Classify every record, in input order. `month` is 1-12, or None to
    skip the month check."""
    cancelled = {str(r.cancels) for r in records if r.is_credit and r.cancels}

    first_seen: dict[tuple, str] = {}
    duplicate_of: dict[int, str] = {}
    for i, r in enumerate(records):
        if not r.ok or str(r.invoice_no) in cancelled:
            continue
        key = (r.vendor, str(r.invoice_no))
        if key in first_seen:
            duplicate_of[i] = first_seen[key]
        else:
            first_seen[key] = r.name

    out = [
        Reviewed(r, _status(r, cancelled, duplicate_of.get(i)), duplicate_of.get(i))
        for i, r in enumerate(records)
    ]

    if month:
        candidates = {id(x.record): x for x in out if x.status == "ok"}
        boundary = check_month_boundary([x.record for x in candidates.values()], month)
        for rec, why, severity in boundary:
            item = candidates[id(rec)]
            item.month_note = why
            if severity == "hard":
                item.status = "outside"
    return out


def included(reviewed: list[Reviewed]) -> list[Extracted]:
    """The records that go on Schedule A."""
    return [x.record for x in reviewed if x.included]
