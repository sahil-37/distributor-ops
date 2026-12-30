"""Blank a filled return workbook so it can ship as a sample template.

    python scripts/excise/blank_workbook.py FILLED.xlsx BLANK.xlsx

In every sheet, the columns that carry a header in row 2 are the schedule's
data columns: every typed value below that header is cleared. Formulas are
kept (the CT-1E arithmetic), and so are the reference tables beside the
schedules (state abbreviations, case sizes). Document properties are reset.

Prints whatever is left in the data columns, which should be nothing.
"""

from __future__ import annotations

import sys

from openpyxl import load_workbook
from openpyxl.packaging.core import DocumentProperties

HEADER_ROW = 2


def blank(src: str, dest: str) -> list[str]:
    wb = load_workbook(src)
    left = []
    for ws in wb.worksheets:
        data_cols = [c.column for c in ws[HEADER_ROW] if c.value not in (None, "")]
        for row in ws.iter_rows(min_row=HEADER_ROW + 1):
            for cell in row:
                if cell.column not in data_cols or cell.value is None:
                    continue
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    continue
                cell.value = None
        for row in ws.iter_rows(min_row=HEADER_ROW + 1):
            for cell in row:
                if (
                    cell.column in data_cols
                    and cell.value is not None
                    and not (isinstance(cell.value, str) and cell.value.startswith("="))
                ):
                    left.append(f"{ws.title}!{cell.coordinate}={cell.value!r}")
    wb.properties = DocumentProperties(creator="", title="Sample template")
    wb.save(dest)
    return left


if __name__ == "__main__":
    remaining = blank(sys.argv[1], sys.argv[2])
    print("\n".join(remaining) if remaining else f"blank: {sys.argv[2]}")
    sys.exit(1 if remaining else 0)
