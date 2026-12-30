"""The API the web app calls, end to end with the sample files."""

import io
import zipfile
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from excise import api

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "excise"


@pytest.fixture
def client():
    return TestClient(api.app)


@pytest.fixture
def sample(client):
    res = client.post("/api/sessions/sample")
    assert res.status_code == 200
    return res.json()


def test_health_reports_samples(client):
    assert client.get("/api/health").json() == {"ok": True, "samples": True}


def test_sample_session_totals(sample):
    t = sample["totals"]
    assert sample["month"] == 7
    assert (t["files"], t["included"], t["set_aside"], t["cigarettes"]) == (12, 7, 5, 796_000)
    assert t["by_vendor"]["Acme Tobacco Co."] == {"invoices": 2, "cigarettes": 174_000}
    assert t["month_notes"] == 1
    credit = next(i for i in sample["items"] if i["status"] == "credit")
    assert credit["status_label"] == "Credit memo"


def test_page_image_carries_the_page_size_for_highlights(client, sample):
    item = next(i for i in sample["items"] if i["pages"] == 2)
    res = client.get(
        f"/api/sessions/{sample['session']}/page", params={"file": item["file"], "page": 1}
    )
    assert res.status_code == 200 and res.content[:4] == b"\x89PNG"
    assert float(res.headers["x-page-width"]) > 500
    assert (
        client.get(
            f"/api/sessions/{sample['session']}/page", params={"file": item["file"], "page": 9}
        ).status_code
        == 404
    )


def test_file_names_cannot_escape_the_session(client, sample):
    res = client.get(f"/api/sessions/{sample['session']}/pdf", params={"file": "../../etc/passwd"})
    assert res.status_code == 404


def test_schedule_a_from_the_bundled_template(client, sample):
    res = client.post(f"/api/sessions/{sample['session']}/schedule-a")
    assert res.status_code == 200 and res.headers["x-rows-written"] == "7"
    ws = openpyxl.load_workbook(io.BytesIO(res.content))["Schedule A"]
    assert sum(ws.cell(row=r, column=5).value for r in range(3, 10)) == 796_000
    assert ws.cell(row=10, column=5).value is None


def test_schedule_a_from_an_uploaded_workbook(client, sample):
    tpl = (SAMPLES / "form-ct1-template.xlsx").read_bytes()
    res = client.post(
        f"/api/sessions/{sample['session']}/schedule-a", files={"template": ("mine.xlsx", tpl)}
    )
    assert res.status_code == 200


def test_upload_accepts_a_zip_and_skips_stamp_receipts(client):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.write(SAMPLES / "invoices" / "Initech_3100005002.pdf", "july/Initech_3100005002.pdf")
        zf.writestr("july/MassTaxConnect.pdf", b"%PDF-1.4 not an invoice")
        zf.writestr("july/notes.txt", b"ignored")
    res = client.post(
        "/api/sessions", files={"files": ("july.zip", buf.getvalue())}, data={"month": "7"}
    )
    body = res.json()
    assert res.status_code == 200 and [i["file"] for i in body["items"]] == [
        "Initech_3100005002.pdf"
    ]


def test_upload_without_pdfs_is_a_clear_error(client):
    res = client.post("/api/sessions", files={"files": ("a.txt", b"x")})
    assert res.status_code == 400 and "No invoice PDFs" in res.json()["detail"]


def test_unreadable_pdf_is_set_aside_not_fatal(client):
    res = client.post("/api/sessions", files={"files": ("broken.pdf", b"not a pdf")})
    item = res.json()["items"][0]
    assert res.status_code == 200 and item["status"] == "review"


def test_expired_session(client):
    assert client.get("/api/sessions/nope").status_code == 404


def test_sessions_are_capped_and_their_files_removed(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_SESSIONS", 2)
    api.SESSIONS.clear()
    dirs = [
        api.SESSIONS[client.post("/api/sessions/sample").json()["session"]].dir for _ in range(3)
    ]
    assert len(api.SESSIONS) == 2 and not Path(dirs[0]).exists()


def test_ecig_sample(client):
    res = client.post("/api/ecig/sample")
    assert res.status_code == 200
    assert (
        res.headers["x-schedule-c"],
        res.headers["x-schedule-b2"],
        res.headers["x-skipped"],
    ) == ("18", "7", "1")
    assert res.headers["x-ties"] == "yes" and "Jul_2026" in res.headers["content-disposition"]


def test_ecig_rejects_the_wrong_export(client):
    res = client.post("/api/ecig", files={"dump": ("x.csv", b"a,b,c\n1,2,3\n")})
    assert res.status_code == 400 and "columns" in res.json()["detail"]


def test_sample_month_ignores_the_configured_vendors(client, tmp_path, monkeypatch):
    # A server set up with real vendors still reads the fictional samples.
    cfg = tmp_path / "vendors.json"
    cfg.write_text('{"vendors": [{"key": "r", "name": "Real Co", "layout": "banded"}]}')
    monkeypatch.setenv("EXCISE_VENDORS", str(cfg))
    body = client.post("/api/sessions/sample").json()
    assert body["totals"]["cigarettes"] == 796_000
    assert "Acme Tobacco Co." in body["totals"]["by_vendor"]
