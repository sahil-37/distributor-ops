"""Extraction against the bundled sample invoices.

The samples are vendor invoices from a real month with every identifying
number and price made up (see samples/README.md), so these are the layouts the parser meets in
production: four vendors, a two-page invoice, a credit memo and a fee-only
debit memo. Expected values were read off each PDF by hand.
"""

import datetime as dt
from pathlib import Path

import pytest

from excise import invoices as inv

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "excise" / "invoices"

# file -> (vendor, invoice no, invoice date, received date, cigarettes)
EXPECTED = {
    "INV_LORL_F2_7777777777_0092294028.pdf": ("ITG Brands", "92294028", "07/02", "07/02", 24_000),
    "INV_LORL_F2_7777777777_0092383047.pdf": ("ITG Brands", "92383047", "07/22", "07/22", 150_000),
    "Invoice_2026-08-15T15_00_24.pdf": ("PhilipMorris USA ", "98836516", "07/10", "07/14", 222_000),
    "Invoice_1255763784.pdf": ("RJReynolds", "1255763784", "07/01", "07/01", 144_000),
    "Invoice_1256168926.pdf": ("Santa Fe Natural", "1256168926", "07/09", "07/09", 24_000),
    "Invoice_1253653114.pdf": ("RJReynolds", "1253653114", "08/06", "08/06", 18_000),
}


def d(md: str) -> dt.datetime:
    return dt.datetime.strptime(f"{md}/2026", "%m/%d/%Y")


@pytest.fixture(scope="module")
def records():
    return {p.name: inv.extract(str(p)) for p in sorted(SAMPLES.glob("*.pdf"))}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_purchase_fields(records, name):
    vendor, number, invoice_date, received, cigarettes = EXPECTED[name]
    r = records[name]
    assert (r.vendor, r.invoice_no, r.invoice_date, r.received_date, r.cigarettes) == (
        vendor,
        number,
        d(invoice_date),
        d(received),
        cigarettes,
    )
    assert r.ok


def test_every_value_records_where_it_was_read(records):
    for name in EXPECTED:
        r = records[name]
        assert {"invoice_no", "invoice_date", "cigarettes"} <= set(r.sources), name
        for src in r.sources.values():
            x0, y0, x1, y1 = src["bbox"]
            assert 0 <= src["page"] < r.pages and x0 < x1 and y0 < y1


def test_rjr_units_are_thousands(records):
    # RJR prints 144.0 under THOUSAND CIGT
    assert records["Invoice_1255763784.pdf"].cigarettes == 144_000


def test_multipage_total_comes_from_the_last_page(records):
    r = records["Invoice_1255763784.pdf"]
    assert r.pages == 2 and r.sources["cigarettes"]["page"] == 1
    assert any("2-page invoice" in n for n in r.notes)


def test_itg_takes_the_invoice_date_not_the_order_date(records):
    # ITG prints Invoice, Billing, Order and Cust Order dates together; the
    # order date (07/21) is a day before the invoice date.
    r = records["INV_LORL_F2_7777777777_0092383047.pdf"]
    assert r.invoice_date == d("07/22") and r.all_dates["order"] == d("07/21")


def test_philip_morris_received_is_the_delivery_date(records):
    r = records["Invoice_2026-08-15T15_00_24.pdf"]
    assert r.invoice_date == d("07/10") and r.received_date == d("07/14")


def test_credit_memo_is_recognised_with_the_invoice_it_cancels(records):
    r = records["Invoice_2026-08-15T15_00_27.pdf"]
    assert r.is_credit and r.cancels == "98966811" and not r.ok
    # It prints a positive quantity, exactly like a purchase.
    assert r.cigarettes == 174_000


def test_fee_only_memo_has_no_cigarettes(records):
    r = records["Invoice_2026-08-15T14_55_27.pdf"]
    assert r.no_cigarettes and not r.cigarettes


def test_vendor_comes_from_the_text_not_the_file_name(tmp_path):
    renamed = tmp_path / "downloaded (3).pdf"
    renamed.write_bytes((SAMPLES / "Invoice_1256168926.pdf").read_bytes())
    r = inv.extract(str(renamed))
    assert r.vendor == "Santa Fe Natural" and r.cigarettes == 24_000


def test_schedule_a_is_written_as_numbers_and_keeps_hand_entered_rows(tmp_path, records):
    import openpyxl

    template = Path(SAMPLES).parent / "form-ct1-template.xlsx"
    with_manual = tmp_path / "template.xlsx"
    wb = openpyxl.load_workbook(template)
    wb["Schedule A"]["D3"] = "Liggett"  # a paper invoice typed in by hand
    wb["Schedule A"]["E3"] = 12_000
    wb.save(with_manual)

    rows = [records[n] for n in EXPECTED if records[n].invoice_date.month == 7]
    out = tmp_path / "out.xlsx"
    written, kept = inv.write_schedule_a(str(with_manual), rows, str(out))
    assert (written, kept) == (len(rows), 1)

    ws = openpyxl.load_workbook(out)["Schedule A"]
    data = [
        [c.value for c in row]
        for row in ws.iter_rows(min_row=3, max_row=2 + written + 1, max_col=5)
    ]
    assert all(isinstance(r[2], int) and isinstance(r[4], int) for r in data[:written])
    assert [r[3] for r in data[:written]] == sorted(
        (r[3] for r in data[:written]),
        key=["ITG Brands", "PhilipMorris USA ", "RJReynolds", "Santa Fe Natural"].index,
    )
    assert data[written][3:5] == ["Liggett", 12_000]


def test_highlight_sits_under_its_label_not_on_a_repeat(records):
    # The credit memo prints its own date under "Date of Document" and again
    # in "CANCELS INVOICE ... DATED 07/16/2026" lower down. The box must mark
    # the header one, or a reviewer checking the boxes is shown the wrong text.
    import pymupdf

    r = records["Invoice_2026-08-15T15_00_27.pdf"]
    page = pymupdf.open(SAMPLES / r.name)[-1]
    label = next(w for w in page.get_text("words") if w[4] == "Document")
    box = r.sources["invoice_date"]["bbox"]
    assert 0 < box[1] - label[1] < 20
