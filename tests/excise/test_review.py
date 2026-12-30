"""Which invoices go on the return. Built from small hand-made records so each
rule is tested on its own, then once against the full sample month."""

import datetime as dt
from pathlib import Path

from excise import invoices as inv
from excise.review import guess_month, included, review

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "excise" / "invoices"


def rec(name, number, day, cigs=6000, vendor="Acme Tobacco Co.", month=7, **kw):
    r = inv.Extracted(f"/x/{name}.pdf")
    r.vendor, r.invoice_no, r.cigarettes = vendor, number, cigs
    r.invoice_date = r.received_date = dt.datetime(2026, month, day)
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def statuses(records, month=7):
    return [x.status for x in review(records, month)]


def test_plain_invoices_are_included():
    assert statuses([rec("a", "1", 2), rec("b", "2", 3)]) == ["ok", "ok"]


def test_credit_memo_and_the_invoice_it_reverses_are_both_set_aside():
    original = rec("orig", "100", 5)
    credit = rec("credit", "101", 6, is_credit=True, cancels="100")
    assert statuses([original, credit]) == ["reversed", "credit"]


def test_second_copy_of_an_invoice_is_a_duplicate():
    out = review([rec("first", "7", 2), rec("again", "7", 2)], 7)
    assert [x.status for x in out] == ["ok", "duplicate"]
    assert out[1].duplicate_of == "first.pdf"


def test_same_number_from_different_vendors_is_not_a_duplicate():
    assert statuses([rec("a", "7", 2), rec("b", "7", 2, vendor="Initech Tobacco")]) == ["ok", "ok"]


def test_unreadable_invoice_needs_review_and_is_never_guessed():
    assert statuses([rec("a", "1", 2, cigs=None)]) == ["review"]


def test_no_cigarettes_is_excluded():
    assert statuses([rec("fee", "1", 2, cigs=None, no_cigarettes=True)]) == ["excluded"]


def test_filed_date_in_another_month_moves_the_invoice_out():
    out = review([rec("aug", "1", 3, month=8)], 7)
    assert out[0].status == "outside" and "outside the filing month" in out[0].month_note


def test_received_in_the_next_month_belongs_to_that_month():
    late = rec("late", "1", 30)
    late.received_date = dt.datetime(2026, 8, 1)
    assert statuses([late]) == ["outside"]


def test_order_date_in_the_prior_month_is_only_noted():
    r = rec("a", "1", 1)
    r.all_dates["order"] = dt.datetime(2026, 6, 29)
    out = review([r], 7)
    assert out[0].status == "ok" and "order 06/29" in out[0].month_note


def test_no_month_means_no_month_check():
    assert statuses([rec("aug", "1", 3, month=8)], month=None) == ["ok"]


def test_guess_month_is_the_most_common_received_month():
    assert guess_month([rec("a", "1", 2), rec("b", "2", 3), rec("c", "3", 4, month=8)]) == 7
    assert guess_month([]) is None


def test_sample_month_end_to_end():
    records = [inv.extract(str(p)) for p in sorted(SAMPLES.glob("*.pdf"))]
    out = review(records, 7)
    by_status = {}
    for x in out:
        by_status.setdefault(x.status, []).append(x.record.invoice_no)
    assert by_status == {
        "ok": [
            "40100231",
            "40100587",
            "70200112",
            "70200276",
            "3100004521",
            "3100005002",
            "3100005873",
        ],
        "outside": ["3100006640"],
        "excluded": ["70200045"],
        "duplicate": ["70200112"],
        "reversed": ["70200391"],
        "credit": ["70200398"],
    }
    assert sum(r.cigarettes for r in included(out)) == 796_000
