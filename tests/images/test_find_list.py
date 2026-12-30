"""The uploaded product list: what is read, what is left out, and the queue."""

import json
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "images"))
import find_image  # noqa: E402
import find_list  # noqa: E402


def csv_file(tmp_path, text, encoding="utf-8"):
    p = tmp_path / "upload.csv"
    p.write_bytes(text.encode(encoding))
    return p


def test_reads_the_catalogue_layout_and_explains_what_it_leaves_out(tmp_path):
    out = find_list.parse(csv_file(tmp_path, (
        "Item Number,Pack,Size / UOM,Description\n"
        "101,24,20 OZ,COLA 20OZ\n102,1,,*B/O*\n103,x,,\n,,,\n101,24,20 OZ,COLA 20OZ\n104,a dozen,,CHIPS\n")))
    assert [(r["row"], r["id"], r["name"], r["pack"], r["size"]) for r in out["rows"]] == [
        (2, "101", "COLA 20OZ", "24", "20 OZ"), (7, "104", "CHIPS", "", "")]
    assert [(s["row"], s["why"]) for s in out["skipped"]] == [
        (3, "not a product description"), (4, "no description"), (6, "repeats an earlier row")]


def test_excel_with_a_title_above_the_header(tmp_path):
    wb = Workbook()
    for row in (["Spring order"], [], ["SKU", "Product Name", "Pack"], [7001.0, "GUM MINT", 12.0]):
        wb.active.append(row)
    wb.save(tmp_path / "upload.xlsx")
    [row] = find_list.parse(tmp_path / "upload.xlsx")["rows"]
    assert (row["id"], row["name"], row["pack"], row["row"]) == ("7001", "GUM MINT", "12", 4)


def test_plain_list_of_descriptions_and_windows_text(tmp_path):
    rows = find_list.parse(csv_file(tmp_path, "CAFÉ BLEND\nCOLA 12OZ\n", "cp1252"))["rows"]
    assert [r["name"] for r in rows] == ["CAFÉ BLEND", "COLA 12OZ"]


def test_unusable_files_say_why(tmp_path):
    with pytest.raises(find_list.ListError, match="Barcode, Price"):
        find_list.parse(csv_file(tmp_path, "Barcode,Price\n1,2\n"))
    with pytest.raises(find_list.ListError, match="No products"):
        find_list.parse(csv_file(tmp_path, "Description,Pack\n"))
    (tmp_path / "upload.xlsx").write_bytes(b"not a workbook")
    with pytest.raises(find_list.ListError, match="could not be opened"):
        find_list.parse(tmp_path / "upload.xlsx")


@pytest.fixture
def lists(tmp_path, monkeypatch):
    monkeypatch.setattr(find_list, "LISTS_DIR", tmp_path)
    monkeypatch.setattr(find_list, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(find_image, "RUNS_DIR", tmp_path / "runs")

    def put(list_id, row, name, at, state="queued"):
        (tmp_path / list_id).mkdir(exist_ok=True)
        find_list.save(tmp_path / list_id / f"row-{row}.json", {
            "row": row, "state": state, "queued_at": at, "name": name, "pack": "", "size": ""})

    return put


def finish(run_id, status="done", reason=""):
    folder = find_image.RUNS_DIR / run_id
    folder.mkdir(parents=True)
    (folder / "status.json").write_text(json.dumps({"status": status, "reason": reason}))


def test_worker_takes_lists_in_order_and_survives_a_failure(lists, tmp_path, monkeypatch):
    lists("b", 2, "SECOND LIST", 200)
    lists("a", 3, "CRASH", 100)
    lists("a", 2, "FIRST", 100)
    monkeypatch.setattr(find_list, "WORKERS", 1)
    seen = []

    def fake(run_id, name, pack, size):
        seen.append(name)
        finish(run_id, "error" if name == "CRASH" else "done", "boom")
        if name == "CRASH":
            raise RuntimeError("boom")
        if name == "FIRST":  # queued while the worker is busy
            lists("c", 2, "ADDED LATER", 300)

    monkeypatch.setattr(find_image, "run", fake)
    find_list.work()
    assert seen == ["FIRST", "CRASH", "SECOND LIST", "ADDED LATER"]
    done = [json.loads(p.read_text()) for p in tmp_path.glob("*/row-*.json")]
    assert len(done) == 4 and all(e["state"] == "finished" and e["run_id"] for e in done)


def test_work_cut_short_is_done_again(lists, monkeypatch):
    lists("a", 2, "HALFWAY", 100, state="running")
    seen = []
    monkeypatch.setattr(find_image, "run", lambda run_id, name, *_: (seen.append(name), finish(run_id)))
    find_list.work()
    assert seen == ["HALFWAY"]


def test_running_out_of_credit_keeps_the_rest_queued(lists, tmp_path, monkeypatch):
    for row in (2, 3, 4):
        lists("a", row, f"COLA {row}", 100)
    monkeypatch.setattr(find_list, "WORKERS", 1)
    seen = []

    def fake(run_id, name, *_):
        seen.append(name)
        ok = name == "COLA 2"
        finish(run_id, "done" if ok else "error", "" if ok else "402 RESOURCE_EXHAUSTED. credits are depleted")

    monkeypatch.setattr(find_image, "run", fake)
    find_list.work()
    assert seen == ["COLA 2", "COLA 3"]  # stopped there, not after failing every product
    states = [json.loads((tmp_path / "a" / f"row-{r}.json").read_text())["state"] for r in (2, 3, 4)]
    assert states == ["finished", "queued", "queued"]
    assert "out of credit" in json.loads((tmp_path / "worker.json").read_text())["why"]
