"""E-cigarette schedules from the sales export."""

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
