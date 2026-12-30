"""E-cigarette excise: fill Schedule C and Schedule B-2 from a sales export.

Ported from ecig_automation.ipynb, and deliberately limited to what that
notebook does. ONLY Schedule C and Schedule B-2 are written. Schedules A-1 and
A-2 are filled in by hand and are never touched here, nor are B-1, B-3, B-4 or
the chart sheet - they pass through exactly as they came in.

Unlike the cigarette side there is nothing to extract - the dump is already
structured - so this just maps columns into the template and splits rows by
state.

    excise ecig "sep ecig dump.csv" "Template E-Cigs.xlsx"
    excise ecig dump.csv template.xlsx --out Oct_2026_ecigs.xlsx

Massachusetts rows (column M) go to Schedule C, everything else to B-2.

The report prints its own grand total on every line. Every row is added up and
compared with it, so an export that was cut short or edited is noticed before
the return is filed (see reconcile).
"""

import datetime as dt
import re
import shutil

import pandas as pd
from openpyxl import load_workbook

# Source columns are referred to by their spreadsheet letters, as in the
# original notebook, so the mapping can be checked against the dump by eye.
SCHEDULE_C = [
    ("A", "AD"),  # date
    ("B", "AE"),
    ("C", None),  # constant 1
    ("D", "J"),  # name / address block
    ("E", "K"),
    ("F", "L"),
    ("G", "M"),  # state
    ("H", "N"),
    ("I", "AA"),
    ("K", "AF"),
    ("L", "AI"),
]

SCHEDULE_B2 = [
    ("A", "AD"),
    ("B", "AE"),
    ("C", "J"),
    ("D", "K"),
    ("E", "L"),
    ("F", "M"),
    ("G", "N"),
    ("H", "AI"),
]

# Columns that must be written as numbers so the schedule totals work.
NUMERIC_C = {"K", "L"}  # quantity, wholesale purchase price
NUMERIC_B2 = {"H"}  # wholesale purchase price


class EcigError(ValueError):
    """The export or the template is not what the schedules need."""


STATE_COL = "M"
PERIOD_COL = "E"  # "Date Range: 7/1/2026 thru 7/31/2026"
DATE_COL, INVOICE_COL = "AD", "AE"
QTY_COL, AMOUNT_COL = "AF", "AI"
GRAND_QTY_COL, GRAND_AMOUNT_COL = "AX", "AY"
FIRST_ROW = 3


def col_index(letter):
    """Spreadsheet column letter -> 0-based position."""
    num = 0
    for ch in letter:
        num = num * 26 + (ord(ch.upper()) - ord("A") + 1)
    return num - 1


def as_cell(value):
    """
    Convert a dump value for the spreadsheet.

    Quantities and prices must land as numbers, not text, or the schedule's
    totals will not add up. Everything else (zip codes, invoice numbers,
    dates) is left as the text it was exported as.
    """
    if value is None:
        return None
    s = str(value).strip()
    if s == "" or s.lower() == "nan":
        return None
    try:
        num = float(s.replace(",", ""))
    except ValueError:
        return value
    return int(num) if num.is_integer() else num


def _number(value) -> float:
    n = as_cell(value)
    return float(n) if isinstance(n, int | float) else 0.0


def _date(text) -> dt.date | None:
    try:
        return dt.datetime.strptime(str(text).strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _has_state(row) -> bool:
    state = str(row.iloc[col_index(STATE_COL)]).strip().upper()
    return bool(state) and state != "NAN"


def reconcile(df) -> dict:
    """
    Check the export against the totals and period it prints about itself.

    `ties` is True or False when the report carries a grand total, None when it
    does not. Rows with no state cannot be filed on either schedule; they are
    listed with their value so someone can place them by hand.
    """
    qty = round(sum(_number(v) for v in df[col_index(QTY_COL)]), 2)
    amount = round(sum(_number(v) for v in df[col_index(AMOUNT_COL)]), 2)

    printed = None
    if df.shape[1] > col_index(GRAND_AMOUNT_COL) and len(df):
        first = df.iloc[0]
        q, a = (as_cell(first.iloc[col_index(c)]) for c in (GRAND_QTY_COL, GRAND_AMOUNT_COL))
        if isinstance(q, int | float) and isinstance(a, int | float):
            printed = {"quantity": round(float(q), 2), "amount": round(float(a), 2)}
    ties = None
    if printed:
        ties = abs(printed["quantity"] - qty) < 0.005 and abs(printed["amount"] - amount) < 0.005

    skipped = [
        {
            "invoice": str(r.iloc[col_index(INVOICE_COL)]),
            "amount": _number(r.iloc[col_index(AMOUNT_COL)]),
        }
        for _, r in df.iterrows()
        if not _has_state(r)
    ]

    period, outside = None, []
    if len(df):
        found = re.findall(r"\d{1,2}/\d{1,2}/\d{4}", str(df.iloc[0, col_index(PERIOD_COL)]))
        dates = [_date(x) for x in found[:2]]
        if len(dates) == 2 and all(dates):
            period = (dates[0], dates[1])
            for _, r in df.iterrows():
                d = _date(r.iloc[col_index(DATE_COL)])
                if d is None or not period[0] <= d <= period[1]:
                    outside.append(str(r.iloc[col_index(INVOICE_COL)]))

    return {
        "quantity": qty,
        "amount": amount,
        "printed": printed,
        "ties": ties,
        "skipped_rows": skipped,
        "skipped_amount": round(sum(r["amount"] for r in skipped), 2),
        "filed_amount": round(amount - sum(r["amount"] for r in skipped), 2),
        "period": period,
        "outside_period": outside,
    }


def read_export(dump_path):
    df = pd.read_csv(dump_path, header=None, dtype=object)
    needed = max(col_index(c) for c in [STATE_COL] + [s for _, s in SCHEDULE_C + SCHEDULE_B2 if s])
    if df.shape[1] <= needed:
        raise EcigError(
            f"the dump has {df.shape[1]} columns but column "
            f"{needed + 1} is needed - is this the right export, "
            "and does it have no header row?"
        )
    return df


def fill(dump_path, template_path, out_path, sheet_c="Schedule C", sheet_b2="Schedule B-2"):
    df = read_export(dump_path)

    shutil.copy(template_path, out_path)
    wb = load_workbook(out_path)
    for name in (sheet_c, sheet_b2):
        if name not in wb.sheetnames:
            raise EcigError(f"the template has no '{name}' sheet (found: {wb.sheetnames})")
        # The real template carries a chart sheet alongside the schedules, and
        # a chart sheet has no cells to write into.
        if not hasattr(wb[name], "cell"):
            raise EcigError(f"'{name}' is a chart sheet, not a worksheet")

    ws_c, ws_b2 = wb[sheet_c], wb[sheet_b2]
    row_c = row_b2 = FIRST_ROW
    skipped = 0

    for _, r in df.iterrows():
        if not _has_state(r):
            skipped += 1
            continue

        if str(r.iloc[col_index(STATE_COL)]).strip().upper() == "MA":
            for dest, src in SCHEDULE_C:
                if src is None:
                    ws_c[f"{dest}{row_c}"] = 1
                    continue
                raw = r.iloc[col_index(src)]
                ws_c[f"{dest}{row_c}"] = as_cell(raw) if dest in NUMERIC_C else raw
            row_c += 1
        else:
            for dest, src in SCHEDULE_B2:
                raw = r.iloc[col_index(src)]
                ws_b2[f"{dest}{row_b2}"] = as_cell(raw) if dest in NUMERIC_B2 else raw
            row_b2 += 1

    wb.save(out_path)
    return {
        "schedule_c": row_c - FIRST_ROW,
        "schedule_b2": row_b2 - FIRST_ROW,
        "skipped": skipped,
        "total": len(df),
        "out": out_path,
        "check": reconcile(df),
    }


def output_name(check: dict | None = None) -> str:
    """Named for the month the report covers, not the month it is run in:
    November's return is prepared in December."""
    month = check["period"][0] if check and check["period"] else dt.date.today()
    return f"{month:%b_%Y}_ecigs.xlsx"
