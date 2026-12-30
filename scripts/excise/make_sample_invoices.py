"""Draw the sample invoices: a month from fictional vendors, from scratch.

    python scripts/excise/make_sample_invoices.py samples/excise/invoices

Nothing here comes from a real document. The vendors, products, item codes,
addresses, invoice numbers and prices are invented; the three layouts carry
only the printed labels and the arrangement the parser reads (see
`excise.invoices`), so the samples exercise every rule it applies:

- a credit memo and the invoice it cancels;
- the same invoice downloaded twice;
- a fee-only memo with no cigarettes;
- a two-page invoice whose total is filled in only on the last page;
- an order placed in the previous month;
- an invoice from the following month;
- quantities printed in thousands, and two vendors sharing one layout.

The output is deterministic, so regenerating changes nothing unless this file
does.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

W, H = 612, 792
INK = (0.1, 0.1, 0.1)
SOFT = (0.42, 0.42, 0.42)
BAND = (0.86, 0.86, 0.86)
RULE = (0.25, 0.25, 0.25)

BUYER = ["SAMPLE WHOLESALE INC", "100 MAIN ST", "ANYTOWN MA 01000"]
FOOTNOTE = "Sample document for demonstration. Vendor, products and every number are fictional."


@dataclass
class Line:
    cases: int
    code: str
    name: str
    qty: int  # cigarettes
    price_m: float  # price per thousand

    @property
    def amount(self) -> float:
        return round(self.qty / 1000 * self.price_m, 2)


@dataclass
class Doc:
    number: str
    date: str
    lines: list[Line] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def cigarettes(self) -> int:
        return sum(x.qty for x in self.lines)

    @property
    def gross(self) -> float:
        return round(sum(x.amount for x in self.lines), 2)


def money(v: float) -> str:
    return f"{v:,.2f}"


class Page:
    def __init__(self, doc: pymupdf.Document):
        self.p = doc.new_page(width=W, height=H)

    def text(self, x, y, s, size=8.5, font="helv", color=INK):
        self.p.insert_text((x, y), s, fontsize=size, fontname=font, color=color)

    def right(self, x1, y, s, size=8.5, font="helv", color=INK):
        w = pymupdf.get_text_length(s, fontname=font, fontsize=size)
        self.text(x1 - w, y, s, size, font, color)

    def box(self, x0, y0, x1, y1, fill=None, width=0.7):
        self.p.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=RULE, fill=fill, width=width)

    def hline(self, x0, x1, y, width=0.6, dashes=None):
        self.p.draw_line((x0, y), (x1, y), color=RULE, width=width, dashes=dashes)

    def footer(self):
        self.text(40, H - 24, FOOTNOTE, 6.5, color=SOFT)


# ---------------------------------------------------------------------------
# Order-block layout: Acme Tobacco Co.
# ---------------------------------------------------------------------------


def acme(d: Doc) -> pymupdf.Document:
    doc = pymupdf.open()
    pg = Page(doc)
    pg.text(40, 58, "ACME TOBACCO CO.", 19, "hebo")
    pg.text(40, 72, "1 Sample Way  |  Anytown, ST 00000  |  (555) 010-0141", 7.5, color=SOFT)
    pg.right(572, 56, "Invoice", 20, "hebo")
    pg.right(572, 70, "Page 1 of 1", 8.5)

    for x0, title in ((40, "BILL TO:"), (316, "SOLD TO / SHIP TO:")):
        pg.box(x0, 92, x0 + 256, 172)
        pg.box(x0, 92, x0 + 256, 108, fill=BAND)
        pg.text(x0 + 8, 104, title, 10, "hebo")
        for i, s in enumerate(BUYER):
            pg.text(x0 + 8, 124 + 13 * i, s, 9.5)

    pg.box(40, 186, 296, 336)
    pg.box(40, 186, 296, 202, fill=BAND)
    pg.text(48, 198, "Order Information:", 10.5, "hebo")
    rows = [
        ("Invoice No. / Date:", f"{d.number}     {d.date}"),
        ("Billing Date:", d.extra["billing"]),
        ("Order No. / Date:", f"{d.extra['order_no']}     {d.extra['order']}"),
        ("Cust Order No.:", d.extra["po"]),
        ("Cust Order Date:", d.extra["order"]),
        ("Warehouse:", "0012"),
    ]
    for i, (label, value) in enumerate(rows):
        y = 218 + 14 * i
        pg.text(48, y, label, 9, "hebo")
        pg.text(150, y, value, 9, "cobo")
    pg.text(48, 316, "Terms:  2% 10 days, net 30", 9)

    pg.box(316, 186, 572, 336)
    pg.box(316, 186, 572, 202, fill=BAND)
    pg.text(324, 198, "Remittance Information:", 10.5, "hebo")
    pg.text(324, 218, "Payment by EFT on the due date.", 9)

    cols = [
        (40, "Quantity"),
        (100, "Item"),
        (160, "Description"),
        (430, "List Price/M"),
        (505, "Amount"),
    ]
    pg.box(40, 352, 572, 368, fill=BAND)
    for x, s in cols:
        pg.text(x + 6, 364, s, 9, "hebo")
    y = 384
    for ln in d.lines:
        pg.right(80, y, f"{ln.cases} CS", 9)
        pg.text(106, y, ln.code, 9)
        pg.text(166, y, ln.name, 9)
        pg.right(498, y, money(ln.price_m), 9)
        pg.right(566, y, money(ln.amount), 9)
        y += 16
    pg.hline(470, 566, y - 6, dashes="[2] 0")
    pg.right(566, y + 8, money(d.gross), 9)

    discount = round(d.gross * 0.02, 2)
    pg.box(40, 672, 572, 728)
    heads = [
        (40, 110, ("Total", "Quantity")),
        (110, 200, ("Total", "Cigarettes")),
        (200, 320, ("Gross", "Invoice Amount")),
        (320, 440, ("Discount", "Amount")),
        (440, 572, ("NET", "INVOICE AMOUNT")),
    ]
    for x0, x1, (a, b) in heads:
        pg.p.draw_line((x0, 672), (x0, 728), color=RULE, width=0.7)
        for k, s in enumerate((a, b)):
            w = pymupdf.get_text_length(s, fontname="hebo", fontsize=9)
            pg.text((x0 + x1 - w) / 2, 685 + 11 * k, s, 9, "hebo")
    pg.hline(40, 572, 702)
    values = [
        (40, 110, str(sum(ln.cases for ln in d.lines))),
        (110, 200, f"{d.cigarettes:,}"),
        (200, 320, money(d.gross)),
        (320, 440, money(-discount)),
        (440, 572, money(d.gross - discount)),
    ]
    for x0, x1, s in values:
        w = pymupdf.get_text_length(s, fontname="helv", fontsize=9.5)
        pg.text((x0 + x1 - w) / 2, 719, s, 9.5)
    pg.text(150, 748, "NO STATE EXCISE TAXES PAID - PURCHASER IS RESPONSIBLE", 10, "hebo")
    pg.footer()
    return doc


# ---------------------------------------------------------------------------
# Document layout: Globex Tobacco USA
# ---------------------------------------------------------------------------


def globex(d: Doc, kind: str = "invoice") -> pymupdf.Document:
    doc = pymupdf.open()
    pg = Page(doc)
    pg.text(200, 60, "GLOBEX TOBACCO USA", 20, "tibo")
    pg.text(214, 76, "200 EXAMPLE AVENUE, ANYTOWN, ST 00000", 8, "cour")
    pg.text(250, 86, "TELEPHONE 555-010-0172", 8, "cour")
    if kind == "credit":
        pg.text(250, 112, "CREDIT MEMO", 14, "tibo")

    pg.text(40, 140, "Bill-to :", 9, "cobo")
    pg.text(40, 230, "Ship-to :", 9, "cobo")
    for base in (156, 246):
        for i, s in enumerate(BUYER):
            pg.text(40, base + 9 * i, s, 8.5, "cour")
    pg.text(352, 150, "Date of Document      Invoice Number", 9, "cobo")
    pg.text(362, 162, f"{d.date}            {d.number}", 9, "cour")
    pg.text(352, 196, "ELECTRONIC PAYMENT PROGRAM", 8.5, "cour")

    pg.box(40, 290, 572, 680)
    heads = [
        "Plant Number",
        "Shipped From",
        "Sales Order Number",
        "Payer Number",
        "Customer Number",
    ]
    vals = ["0400", "Anytown", d.extra["sales_order"], "10001", "10001"]
    for i, (a, b) in enumerate(zip(heads, vals, strict=True)):
        x = 60 + 104 * i
        pg.text(x, 304, a, 9, "tibo")
        pg.text(x + 12, 316, b, 9, "tiro")
    pg.hline(40, 572, 322)

    cols = [
        (46, "Cases"),
        (92, "Item No."),
        (150, "Brand"),
        (330, "Size"),
        (372, "Quantity"),
        (436, "Price"),
        (476, "Per"),
        (526, "Amount"),
    ]
    for x, s in cols:
        pg.text(x, 336, s, 7.5, "tibo")
    y = 350
    for ln in d.lines:
        if ln.qty:
            pg.text(56, y, str(ln.cases), 8, "tiro")
        pg.text(96, y, ln.code, 8, "tiro")
        pg.text(150, y, ln.name, 8, "tiro")
        if ln.qty:
            pg.text(334, y, "20", 8, "tiro")
            pg.right(410, y, f"{ln.qty:,}", 8, "tiro")
            pg.right(462, y, money(ln.price_m), 8, "tiro")
            pg.text(480, y, "M", 8, "tiro")
        pg.right(566, y, money(ln.amount if ln.qty else ln.price_m), 8, "tiro")
        y += 11

    pg.hline(40, 572, 520, 1.2)
    pg.text(150, 540, f"Purchase Order #: {d.extra['po']}", 9, "cour")
    if "delivery" in d.extra:
        pg.text(150, 552, f"Delivery Date: {d.extra['delivery']}", 9, "cour")
    if kind == "credit":
        pg.text(150, 576, f"CANCELS INVOICE {d.extra['cancels']} DATED {d.date}", 9, "cour")
    pg.hline(40, 572, 600, 1.2)

    if d.cigarettes:
        totals = [
            ("Total Cases", str(sum(ln.cases for ln in d.lines)), 618),
            ("Total 20S Cigarettes", f"{d.cigarettes:,}", 630),
        ]
        for label, value, yy in totals:
            pg.text(52, yy, label, 9.5, "cobo")
            pg.right(250, yy, value, 9.5, "cour")
        # The value sits on the label's baseline in a smaller face, as printed.
        pg.text(52, 643, "Total Cigarettes", 12, "cobo")
        pg.right(250, 643, f"{d.cigarettes:,}", 9.5, "cour")
    gross = d.gross if d.cigarettes else sum(ln.price_m for ln in d.lines)
    pg.text(400, 630, "Gross Amount", 8, "tibo")
    pg.right(566, 630, money(gross), 8, "tiro")
    pg.text(400, 641, "Total Due", 8, "tibo")
    pg.right(566, 641, money(gross) + ("-" if kind == "credit" else ""), 8, "tiro")
    pg.text(40, 700, "Terms:", 9, "cour")
    pg.text(40, 710, "Payment is drafted electronically on the document date.", 9, "cour")
    pg.footer()
    return doc


# ---------------------------------------------------------------------------
# Banded layout: Initech Tobacco and Initech Naturals
# ---------------------------------------------------------------------------


def initech(d: Doc, vendor: str, pages: list[list[Line]]) -> pymupdf.Document:
    doc = pymupdf.open()
    n = len(pages)
    for i, lines in enumerate(pages):
        pg = Page(doc)
        pg.text(40, 50, vendor, 15, "hebo")
        pg.text(40, 64, "P.O. Box 0000, Anytown, ST 00000", 8)
        pg.text(40, 74, "Phone (555) 010-0186", 8)
        pg.text(250, 86, "INVOICE", 17, "hebo")

        # Header boxes: labels, then values on the line beneath.
        cells = [
            (352, 432, "ACCOUNT NO.", "50000000"),
            (432, 502, "INVOICE DATE", d.date),
            (502, 572, "INVOICE NO.", d.number),
        ]
        for x0, x1, label, value in cells:
            pg.box(x0, 38, x1, 46, fill=BAND)
            w = pymupdf.get_text_length(label, fontname="helv", fontsize=6)
            pg.text((x0 + x1 - w) / 2, 44.5, label, 6)
            pg.box(x0, 46, x1, 62)
            pg.text(x0 + 4, 58, value, 8.5)
        pg.box(432, 74, 572, 82, fill=BAND)
        pg.text(486, 80.5, "CARRIER", 6)
        pg.box(432, 82, 572, 96)
        pg.text(468, 92, "SAMPLE FREIGHT", 8)

        for x0, title in ((52, "BILL TO"), (300, "SHIP TO")):
            pg.text(x0, 132, title, 8.5, "hebo")
            for k, s in enumerate(BUYER):
                pg.text(x0 + 70, 132 + 11 * k, s, 8.5, "hebo" if k == 2 else "helv")

        band = [
            (40, "SHIPDATE", d.date),
            (112, "B / L NUMBER", d.extra["bol"]),
            (200, "PURCHASE ORDER OR CONTRACT NO", d.extra["po"]),
            (380, "ORDER SOURCE", "WEB"),
            (452, "ORDER DATE", d.extra["order"]),
            (522, "OPERATOR", "E:EX0001"),
        ]
        pg.box(40, 214, 572, 222, fill=BAND)
        pg.box(40, 222, 572, 238)
        for x, label, value in band:
            pg.text(x + 4, 220, label, 6, "hebo")
            pg.text(x + 4, 233, value, 8.5)

        cols = [
            (40, "QUANTITY"),
            (96, "ITEM NO"),
            (150, "SZE/CTNS"),
            (205, "ITEM NAME"),
            (380, "QTY"),
            (440, "ITEM PRICE"),
            (510, "BILLING AMOUNT"),
        ]
        pg.box(40, 240, 572, 248, fill=BAND)
        for x, s in cols:
            pg.text(x + 4, 246, s, 6, "hebo")
        pg.box(40, 248, 572, 690)
        y = 264
        if i > 0:
            pg.text(240, y, "* BROUGHT FORWARD *", 8.5, "hebo")
            y += 14
        for ln in lines:
            pg.right(80, y, f"{ln.cases:.2f}", 8.5)
            pg.text(100, y, ln.code, 8.5)
            pg.text(154, y, f"{ln.qty // 1000}.000M", 8.5)
            pg.text(210, y, ln.name, 8.5)
            pg.right(420, y, f"{ln.qty:,}", 8.5)
            pg.right(490, y, money(ln.price_m), 8.5)
            pg.right(566, y, money(ln.amount), 8.5)
            y += 22

        last = i == n - 1
        if last:
            gross = round(sum(x.amount for pl in pages for x in pl), 2)
            terms = round(gross * 0.02, 2)
            y += 10
            pg.text(220, y, "DISCOUNTABLE GROSS", 8.5, "hebo")
            pg.right(566, y, money(gross), 8.5, "hebo")
            pg.text(220, y + 16, "LESS TERMS DISCOUNT", 8.5, "hebo")
            pg.text(224, y + 28, "2.00-%", 8.5)
            pg.right(566, y + 28, money(terms) + "-", 8.5)

        # Totals band: printed on every page, filled in only on the last.
        heads = [
            (40, 120, "TOTAL QUANTITY"),
            (120, 190, "SHIP WEIGHT"),
            (190, 300, "THOUSAND CIGT"),
            (420, 496, "TERMS DISCOUNT"),
            (496, 572, "INVOICE AMOUNT"),
        ]
        for x0, x1, s in heads:
            pg.box(x0, 694, x1, 702, fill=BAND)
            w = pymupdf.get_text_length(s, fontname="hebo", fontsize=6)
            pg.text((x0 + x1 - w) / 2, 700, s, 6, "hebo")
            pg.box(x0, 702, x1, 730)
        pg.text(306, 708, "Payment is drafted electronically", 6.5)
        pg.text(306, 716, "on the invoice date.", 6.5)
        if last:
            all_lines = [x for pl in pages for x in pl]
            pg.text(194, 714, "20's", 8.5)
            pg.right(296, 714, f"{d.cigarettes / 1000:.1f}", 8.5)
            pg.right(108, 714, f"{sum(x.cases for x in all_lines):.2f}", 8.5)
            pg.right(178, 714, str(12 * len(all_lines)), 8.5)
            pg.right(490, 714, money(terms) + "-", 8.5)
            pg.right(566, 714, money(gross - terms), 8.5)
        pg.text(500, 746, f"Pg {i + 1}  of  {n}", 8.5)
        pg.footer()
    return doc


# ---------------------------------------------------------------------------
# The month
# ---------------------------------------------------------------------------


def month() -> dict[str, pymupdf.Document]:
    out: dict[str, pymupdf.Document] = {}

    a1 = Doc(
        "40100231",
        "07/02/2026",
        [
            Line(2, "10011", "ACME GOLD BOX (6M)", 12_000, 148.40),
            Line(2, "10012", "ACME GOLD 100S BOX (6M)", 12_000, 148.40),
        ],
        {"billing": "07/01/2026", "order_no": "51200118", "order": "07/01/2026", "po": "30417"},
    )
    a2 = Doc(
        "40100587",
        "07/22/2026",
        [
            Line(3, "10011", "ACME GOLD BOX (6M)", 18_000, 148.40),
            Line(21, "10015", "ACME RED 100S BOX (6M)", 126_000, 148.40),
            Line(1, "10031", "ACME MENTHOL BOX (6M)", 6_000, 152.10),
        ],
        {"billing": "07/21/2026", "order_no": "51200436", "order": "07/21/2026", "po": "30455"},
    )
    out["ACME_INV_0040100231.pdf"] = acme(a1)
    out["ACME_INV_0040100587.pdf"] = acme(a2)

    fee = Doc(
        "70200045",
        "07/24/2026",
        [Line(0, "FEE", "UNDER MIN FEE 2026-06-29 (PO# 30402)", 0, 175.00)],
        {"sales_order": "8800120", "po": "30402"},
    )
    g1 = Doc(
        "70200112",
        "07/03/2026",
        [
            Line(2, "2041", "GLOBEX FULL FLAVOR BOX", 12_000, 301.20),
            Line(2, "2042", "GLOBEX FULL FLAVOR 100 BOX", 12_000, 301.20),
            Line(4, "2051", "GLOBEX LIGHT BOX", 24_000, 301.20),
            Line(8, "2052", "GLOBEX LIGHT 100 BOX", 48_000, 301.20),
            Line(10, "2061", "GLOBEX MENTHOL BOX", 60_000, 305.80),
            Line(6, "2071", "GLOBEX SILVER PACK BOX", 36_000, 296.50),
        ],
        {"sales_order": "8800131", "po": "30420", "delivery": "07/07/2026"},
    )
    g2 = Doc(
        "70200276",
        "07/10/2026",
        [
            Line(1, "2041", "GLOBEX FULL FLAVOR BOX", 6_000, 301.20),
            Line(2, "2042", "GLOBEX FULL FLAVOR 100 BOX", 12_000, 301.20),
            Line(4, "2051", "GLOBEX LIGHT BOX", 24_000, 301.20),
            Line(8, "2052", "GLOBEX LIGHT 100 BOX", 48_000, 301.20),
            Line(10, "2061", "GLOBEX MENTHOL BOX", 60_000, 305.80),
            Line(12, "2071", "GLOBEX SILVER PACK BOX", 72_000, 296.50),
        ],
        {"sales_order": "8800167", "po": "30431", "delivery": "07/14/2026"},
    )
    g3_lines = [
        Line(1, "2041", "GLOBEX FULL FLAVOR BOX", 6_000, 301.20),
        Line(2, "2051", "GLOBEX LIGHT BOX", 12_000, 301.20),
        Line(4, "2052", "GLOBEX LIGHT 100 BOX", 24_000, 301.20),
        Line(8, "2061", "GLOBEX MENTHOL BOX", 48_000, 305.80),
        Line(14, "2071", "GLOBEX SILVER PACK BOX", 84_000, 296.50),
    ]
    g3 = Doc(
        "70200391",
        "07/16/2026",
        g3_lines,
        {"sales_order": "8800190", "po": "30440", "delivery": "07/20/2026"},
    )
    credit = Doc(
        "70200398",
        "07/16/2026",
        g3_lines,
        {"sales_order": "8800190", "po": "30440", "cancels": "70200391"},
    )
    out["Globex_2026-07-25T09_14_02.pdf"] = globex(fee)
    out["Globex_2026-07-25T09_15_40.pdf"] = globex(g1)
    out["Globex_2026-07-25T09_16_05.pdf"] = globex(g1)  # the same invoice, downloaded twice
    out["Globex_2026-07-25T09_17_11.pdf"] = globex(g2)
    out["Globex_2026-07-25T09_18_30.pdf"] = globex(g3)
    out["Globex_2026-07-25T09_19_02.pdf"] = globex(credit, "credit")

    p1 = [
        Line(1, "3010447", "INITECH BLUE 100 BOX 12M", 12_000, 372.60),
        Line(1, "3010452", "INITECH BLUE BOX 12M", 12_000, 372.60),
        Line(1, "3010468", "INITECH RED 100 BOX 12M", 12_000, 372.60),
        Line(1, "3010471", "INITECH RED BOX 12M", 12_000, 372.60),
    ]
    p2 = [
        Line(1, "3010480", "INITECH SILVER 100 BOX 12M", 12_000, 372.60),
        Line(1, "3010483", "INITECH SILVER BOX 12M", 12_000, 372.60),
        Line(1, "3010495", "INITECH MENTHOL 100 BOX 12M", 12_000, 378.10),
        Line(1, "3010498", "INITECH MENTHOL BOX 12M", 12_000, 378.10),
        Line(2, "3010512", "INITECH GOLD KINGS 6M", 24_000, 368.90),
        Line(1, "3010520", "INITECH GOLD 100 BOX 12M", 12_000, 368.90),
        Line(1, "3010523", "INITECH ORANGE BOX 12M", 12_000, 368.90),
    ]
    i1 = Doc(
        "3100004521",
        "07/01/2026",
        p1 + p2,
        {"bol": "8800412233", "po": "30401", "order": "06/29/2026"},
    )
    i2_lines = [
        Line(1, "3010530", "INITECH WIDE BOX 10M", 10_000, 380.40),
        Line(1, "3010512", "INITECH GOLD KINGS 6M", 6_000, 368.90),
        Line(2, "3010447", "INITECH BLUE 100 BOX 12M", 24_000, 372.60),
    ]
    i2 = Doc(
        "3100005873",
        "07/23/2026",
        i2_lines,
        {"bol": "8800419870", "po": "30448", "order": "07/21/2026"},
    )
    i3_lines = [
        Line(1, "3010447", "INITECH BLUE 100 BOX 12M", 12_000, 372.60),
        Line(1, "3010512", "INITECH GOLD KINGS 6M", 6_000, 368.90),
    ]
    i3 = Doc(
        "3100006640",
        "08/06/2026",
        i3_lines,
        {"bol": "8800425517", "po": "30472", "order": "08/04/2026"},
    )
    n_lines = [
        Line(1, "4020011", "NATURALS BLUE 12M", 12_000, 402.30),
        Line(1, "4020014", "NATURALS YELLOW 12M", 12_000, 402.30),
    ]
    n1 = Doc(
        "3100005002",
        "07/09/2026",
        n_lines,
        {"bol": "8800415541", "po": "30425", "order": "07/07/2026"},
    )
    out["Initech_3100004521.pdf"] = initech(i1, "INITECH TOBACCO COMPANY", [p1, p2])
    out["Initech_3100005002.pdf"] = initech(n1, "INITECH NATURALS", [n_lines])
    out["Initech_3100005873.pdf"] = initech(i2, "INITECH TOBACCO COMPANY", [i2_lines])
    out["Initech_3100006640.pdf"] = initech(i3, "INITECH TOBACCO COMPANY", [i3_lines])
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    out_dir = Path(argv[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, doc in month().items():
        doc.set_metadata({"title": "Sample invoice", "creator": "make_sample_invoices.py"})
        doc.save(out_dir / name, garbage=4, deflate=True, no_new_id=True)
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
