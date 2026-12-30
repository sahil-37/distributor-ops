"""Who the invoices come from: names, how to recognise them, where to get them.

The parser knows three invoice *layouts* (see `excise.invoices`). Which
vendors print which layout, the exact name each must carry on Schedule A, the
text that identifies a vendor's invoices and its download portal are
configuration, not code. They are read from the JSON file named by the
`EXCISE_VENDORS` environment variable:

    {
      "vendors": [
        {
          "key": "acme",                       # short id, used by `excise fetch --vendor`
          "name": "Acme Tobacco Co.",          # exactly as Schedule A must show it
          "layout": "order-block",             # order-block | document | banded
          "markers": ["Acme Tobacco"],         # text found only on this vendor's invoices
          "filename": "^ACME_INV_0*(?P<no>\\\\d+)\\\\.pdf$",  # the portal's download name
          "portal": "https://portal.example.com/login"
        }
      ],
      "schedule_order": ["acme"]                # optional: row order on Schedule A
    }

Markers match regardless of case and spacing. When several vendors share a
layout, the first whose marker appears on the invoice wins; a layout with a
single vendor needs no marker. A `filename` pattern is a fallback for
recognising the layout, and when it has a `no` group, the invoice number in the
file name is cross-checked against the one printed on the page.

Without `EXCISE_VENDORS`, the fictional vendors of the bundled sample invoices
are used.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache

LAYOUTS = ("order-block", "document", "banded")

# Printed labels that identify each layout whoever the vendor is.
LAYOUT_LABELS = {
    "order-block": "Invoice No. / Date:",
    "document": "Date of Document",
    "banded": "THOUSAND CIGT",
}


@dataclass(frozen=True)
class Vendor:
    key: str
    name: str
    layout: str
    markers: tuple[str, ...] = ()
    filename: str | None = None
    portal: str | None = None

    def marked_in(self, text: str) -> bool:
        squashed = _squash(text)
        return any(_squash(m) in squashed for m in self.markers)


@dataclass(frozen=True)
class Directory:
    vendors: tuple[Vendor, ...]
    schedule_order: tuple[str, ...]

    def names(self) -> list[str]:
        """Vendor names in Schedule A order."""
        by_key = {v.key: v for v in self.vendors}
        return [by_key[k].name for k in self.schedule_order]

    def portals(self) -> dict[str, tuple[str, str]]:
        return {v.key: (v.name, v.portal) for v in self.vendors if v.portal}

    def identify(self, text: str, filename: str) -> tuple[str | None, Vendor | None]:
        """The invoice's layout, and its vendor when that can be told apart."""
        layout = None
        for name in LAYOUTS:
            if LAYOUT_LABELS[name] in text or any(
                v.layout == name and v.marked_in(text) for v in self.vendors
            ):
                layout = name
                break
        if layout is None:
            # The text is unexpectedly unreadable: fall back to the file name.
            for v in self.vendors:
                if v.filename and re.search(v.filename, filename):
                    layout = v.layout
                    break
        if layout is None:
            return None, None
        candidates = [v for v in self.vendors if v.layout == layout]
        marked = [v for v in candidates if v.marked_in(text)]
        if marked:
            return layout, marked[0]
        return layout, candidates[0] if len(candidates) == 1 else None

    def number_in_filename(self, filename: str) -> str | None:
        """The invoice number a portal put in the download's name, if any."""
        for v in self.vendors:
            if v.filename and "(?P<no>" in v.filename:
                m = re.search(v.filename, filename)
                if m:
                    return m.group("no")
        return None


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).upper()


# The fictional vendors that issue the bundled sample invoices.
SAMPLE = {
    "vendors": [
        {
            "key": "acme",
            "name": "Acme Tobacco Co.",
            "layout": "order-block",
            "markers": ["Acme Tobacco"],
            "filename": r"^ACME_INV_0*(?P<no>\d+)\.pdf$",
        },
        {
            "key": "globex",
            "name": "Globex Tobacco USA",
            "layout": "document",
            "markers": ["Globex Tobacco"],
            "filename": r"^Globex_\d{4}-\d{2}-\d{2}T",
        },
        {
            "key": "initech-naturals",
            "name": "Initech Naturals",
            "layout": "banded",
            "markers": ["INITECH NATURALS"],
            "filename": r"^Initech_(?P<no>\d+)\.pdf$",
        },
        {
            "key": "initech",
            "name": "Initech Tobacco",
            "layout": "banded",
            "markers": ["INITECH TOBACCO"],
            "filename": r"^Initech_(?P<no>\d+)\.pdf$",
        },
    ],
    "schedule_order": ["acme", "globex", "initech", "initech-naturals"],
}


def parse(config: dict) -> Directory:
    vendors = []
    for raw in config["vendors"]:
        if raw["layout"] not in LAYOUTS:
            raise ValueError(f"vendor {raw['key']!r}: unknown layout {raw['layout']!r}")
        vendors.append(
            Vendor(
                key=raw["key"],
                name=raw["name"],
                layout=raw["layout"],
                markers=tuple(raw.get("markers", ())),
                filename=raw.get("filename"),
                portal=raw.get("portal"),
            )
        )
    keys = [v.key for v in vendors]
    order = tuple(config.get("schedule_order") or keys)
    unknown = set(order) - set(keys)
    if unknown:
        raise ValueError(f"schedule_order names unknown vendors: {sorted(unknown)}")
    return Directory(tuple(vendors), order)


@lru_cache(maxsize=4)
def _load(path: str) -> Directory:
    if not path:
        return parse(SAMPLE)
    with open(path) as f:
        return parse(json.load(f))


def directory() -> Directory:
    """The configured vendors (`EXCISE_VENDORS`), or the sample ones."""
    return _load(os.environ.get("EXCISE_VENDORS", ""))


def sample() -> Directory:
    """The fictional vendors of the bundled sample invoices, whatever is
    configured. The demo always reads the samples with these."""
    return _load("")
