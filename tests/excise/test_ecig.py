"""E-cigarette schedules from the sales export."""

import csv
from pathlib import Path

import openpyxl
import pytest

from excise import ecig

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "excise"


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    out = tmp_path_factory.mktemp("ecig") / "out.xlsx"
    res = ecig.fill(
        str(SAMPLES / "ecig-sales-export.csv"), str(SAMPLES / "ecig-template.xlsx"), str(out)
    )
    return res, openpyxl.load_workbook(out)


def test_massachusetts_rows_go_to_schedule_c_others_to_b2(filled):
    res, wb = filled
    assert (res["schedule_c"], res["schedule_b2"], res["skipped"], res["total"]) == (18, 7, 1, 26)
    c, b2 = wb["Schedule C"], wb["Schedule B-2"]
    assert {c.cell(row=r, column=7).value for r in range(3, 21)} == {"MA"}
    assert "MA" not in {b2.cell(row=r, column=6).value for r in range(3, 10)}


def test_quantities_and_prices_are_numbers_not_text(filled):
    _, wb = filled
    c = wb["Schedule C"]
    for r in range(3, 21):
        assert isinstance(c[f"K{r}"].value, int | float)
        assert isinstance(c[f"L{r}"].value, int | float)


def test_hand_filled_schedules_are_left_alone(filled, tmp_path):
    _, wb = filled
    assert wb["Schedule A-1"]["A3"].value is None and wb["Schedule B-1"]["A3"].value is None


def test_as_cell():
    assert ecig.as_cell("1,234.50") == 1234.5
    assert ecig.as_cell("2.00") == 2
    assert ecig.as_cell("nan") is None


def test_wrong_export_is_explained(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    with pytest.raises(ecig.EcigError, match="columns"):
        ecig.fill(str(bad), str(SAMPLES / "ecig-template.xlsx"), str(tmp_path / "o.xlsx"))


def _export(tmp_path, edit):
    """The sample export with its rows changed by `edit`."""
    with open(SAMPLES / "ecig-sales-export.csv", newline="") as fh:
        lines = edit(list(csv.reader(fh)))
    path = tmp_path / "export.csv"
    with open(path, "w", newline="") as fh:
        csv.writer(fh).writerows(lines)
    return ecig.reconcile(ecig.read_export(str(path)))


def test_sample_ties_to_the_total_the_report_prints(filled):
    check = filled[0]["check"]
    assert check["ties"] is True
    assert check["printed"] == {"quantity": 51.0, "amount": 3103.94}
    assert check["filed_amount"] + check["skipped_amount"] == pytest.approx(3103.94)
    assert len(check["skipped_rows"]) == 1 and check["skipped_amount"] > 0


def test_schedules_hold_exactly_the_filed_amount(filled):
    res, wb = filled
    c = sum(wb["Schedule C"][f"L{r}"].value for r in range(3, 21))
    b2 = sum(wb["Schedule B-2"][f"H{r}"].value for r in range(3, 10))
    assert c + b2 == pytest.approx(res["check"]["filed_amount"])


def test_a_cut_short_export_does_not_tie(tmp_path):
    assert _export(tmp_path, lambda rows: rows[:-3])["ties"] is False


def test_an_edited_amount_does_not_tie(tmp_path):
    def edit(rows):
        rows[0][34] = "1.00"
        return rows

    assert _export(tmp_path, edit)["ties"] is False


def test_no_printed_total_is_unknown_not_a_pass(tmp_path):
    def edit(rows):
        return [r[:48] for r in rows]

    assert _export(tmp_path, edit)["ties"] is None


def test_lines_outside_the_reports_dates_are_listed(tmp_path):
    def edit(rows):
        rows[1][29] = "06/30/2026"
        return rows

    check = _export(tmp_path, edit)
    assert check["outside_period"] == [check_row(1)]


def check_row(n):
    with open(SAMPLES / "ecig-sales-export.csv", newline="") as fh:
        return list(csv.reader(fh))[n][30]


def test_file_is_named_for_the_month_reported(filled):
    assert ecig.output_name(filled[0]["check"]) == "Jul_2026_ecigs.xlsx"
