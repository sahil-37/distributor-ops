"""The tool that makes the shareable sample invoices. Run against a synthetic
PDF whose address lines are packed tightly, as on the PM and RJR layouts:
there, redacting one line used to wipe the lines above and below it."""

import pymupdf
import pytest
import redact_samples as rs

TERMS = {
    "phrases": {
        "ACME WHOLESALE INC": "SAMPLE WHOLESALE INC",
        "12 OAK ST": "100 MAIN ST",
        "SOMEWHERE": "ANYTOWN",
    },
    "numbers": {"1234567890": "7777777777"},
    "forbidden": ["ACME", "OAK ST", "SOMEWHERE", "1234567890"],
}


@pytest.fixture
def original(tmp_path):
    path = tmp_path / "Invoice_1234567890.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    y = 100
    for line in [
        "ACME WHOLESALE INC",
        "12 OAK ST",
        "SOMEWHERE MA  01234",
        "Account 1234567890",
        "License#:1234567890",
        "Total 91234567890",
    ]:
        page.insert_text((72, y), line, fontname="cour", fontsize=10)
        y += 9  # tighter than the text boxes are tall
    doc.set_metadata({"author": "ACME WHOLESALE INC"})
    doc.save(path)
    return path


def test_original_is_flagged(original):
    assert rs.leaks(original, TERMS["forbidden"])


def test_redacted_copy_is_clean_and_complete(original, tmp_path):
    out = tmp_path / "out.pdf"
    rs.redact(original, out, TERMS)
    assert rs.leaks(out, TERMS["forbidden"]) == []
    assert rs.lost_or_extra_words(original, out, TERMS) == []
    text = pymupdf.open(out)[0].get_text()
    for kept in ["SAMPLE WHOLESALE INC", "100 MAIN ST", "ANYTOWN", "MA", "01234", "7777777777"]:
        assert kept in text


def test_numbers_inside_longer_numbers_are_left_alone(original, tmp_path):
    out = tmp_path / "out.pdf"
    rs.redact(original, out, TERMS)
    assert "91234567890" in pymupdf.open(out)[0].get_text()


def test_split_matches_are_merged():
    a, b = pymupdf.Rect(10, 10, 40, 20), pymupdf.Rect(41, 10, 90, 20)
    assert rs._merge([b, a]) == [pymupdf.Rect(10, 10, 90, 20)]
    assert len(rs._merge([a, pymupdf.Rect(10, 30, 40, 40)])) == 2


def test_amounts_are_scaled_but_quantities_and_percentages_are_not(tmp_path):
    """Two-decimal figures mean different things: an amount is changed, a
    case count, thousands of cigarettes or a percentage is not."""
    src = tmp_path / "amounts.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for y, (x, text) in enumerate(
        [
            (72, "4.00"),  # cases
            (72, "18.00"),  # thousands of cigarettes
            (72, "2.30"),  # discount percent, unsigned
            (72, "2.00-"),
            (99, "%"),  # signed percent with the % printed beside it
            (72, "1,234.56-"),
            (72, "$40.00"),
            (72, "MA6.00-Ctn"),
            (72, "300.00"),
        ]
    ):
        page.insert_text(
            (x, 100 + 14 * (y - (1 if x == 99 else 0))), text, fontname="helv", fontsize=10
        )
    doc.save(src)

    terms = {
        "phrases": {},
        "numbers": {},
        "forbidden": [],
        "money": {"seed": 1, "min": 0.5, "max": 0.5},
    }
    out = tmp_path / "out.pdf"
    swaps = rs.redact(src, out, terms)
    assert dict(swaps) == {
        "1,234.56-": "617.28-",
        "$40.00": "$20.00",
        "MA6.00-Ctn": "MA3.00-Ctn",
        "300.00": "150.00",
    }
    assert rs.lost_or_extra_words(src, out, terms, swaps) == []
    words = pymupdf.open(out)[0].get_text().split()
    for kept in ["4.00", "18.00", "2.30", "2.00-", "617.28-", "$20.00"]:
        assert kept in words
