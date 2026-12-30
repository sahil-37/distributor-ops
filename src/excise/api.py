"""HTTP API behind the Excise Returns screens of the web app.

    excise serve                  # http://127.0.0.1:8000, proxied by the web app

A session is one batch of uploaded invoices, held in a temporary directory for
as long as the server runs; nothing is written back to the month folders.

    POST /api/sessions                 upload PDFs (or a zip) and extract them
    POST /api/sessions/sample          the same, with the bundled sample invoices
    GET  /api/sessions/{id}/page       one page as a PNG, for the highlight view
    GET  /api/sessions/{id}/pdf        the original PDF
    POST /api/sessions/{id}/schedule-a the filled Form CT-1 workbook
    POST /api/ecig                     fill the e-cigarette schedules
    POST /api/ecig/sample              the same, with the bundled sample export
"""

from __future__ import annotations

import datetime as dt
import io
import os
import shutil
import tempfile
import uuid
import zipfile
from collections import OrderedDict
from pathlib import Path

import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from . import ecig, vendors
from . import invoices as inv
from .review import STATUS_LABELS, Reviewed, guess_month, included, review

SAMPLES_DIR = Path(
    os.environ.get("EXCISE_SAMPLES_DIR", Path(__file__).resolve().parents[2] / "samples" / "excise")
)
SAMPLE_MONTH = 7  # the bundled invoices are a July return
MAX_SESSIONS = 20
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

app = FastAPI(title="Excise Returns API")


class Session:
    def __init__(
        self,
        records: list[inv.Extracted],
        month: int | None,
        directory: str,
        known: vendors.Directory,
    ):
        self.records = records
        self.month = month
        self.dir = directory
        self.vendors = known

    def reviewed(self) -> list[Reviewed]:
        return review(self.records, self.month)


# Oldest first, so the store can be capped without leaking temp directories.
SESSIONS: OrderedDict[str, Session] = OrderedDict()


def _remember(session: Session) -> str:
    sid = uuid.uuid4().hex
    SESSIONS[sid] = session
    while len(SESSIONS) > MAX_SESSIONS:
        _, old = SESSIONS.popitem(last=False)
        shutil.rmtree(old.dir, ignore_errors=True)
    return sid


def _session(sid: str) -> Session:
    sess = SESSIONS.get(sid)
    if not sess:
        raise HTTPException(404, "This session has expired. Load the invoices again.")
    return sess


def _file_in(sess: Session, name: str) -> str:
    path = os.path.join(sess.dir, os.path.basename(name))
    if not os.path.exists(path):
        raise HTTPException(404, "file not found")
    return path


# ---------------------------------------------------------------------------
# Payload
# ---------------------------------------------------------------------------


def _iso(d: dt.datetime | None) -> str | None:
    return d.strftime("%Y-%m-%d") if d else None


def _item(x: Reviewed) -> dict:
    r = x.record
    return {
        "file": r.name,
        "vendor": (r.vendor or "Unknown").strip(),
        "invoice_no": str(r.invoice_no) if r.invoice_no else None,
        "invoice_date": _iso(r.invoice_date),
        "received_date": _iso(r.received_date),
        "cigarettes": r.cigarettes,
        "status": x.status,
        "status_label": STATUS_LABELS[x.status],
        "notes": r.notes,
        "month_note": x.month_note,
        "duplicate_of": x.duplicate_of,
        "cancels": r.cancels,
        "sources": r.sources,
        "pages": r.pages,
    }


def payload(sid: str, sess: Session) -> dict:
    items = [_item(x) for x in sess.reviewed()]
    kept = [i for i in items if i["status"] == "ok"]
    by_vendor: dict[str, dict] = {}
    for i in kept:
        v = by_vendor.setdefault(i["vendor"], {"invoices": 0, "cigarettes": 0})
        v["invoices"] += 1
        v["cigarettes"] += i["cigarettes"] or 0
    return {
        "session": sid,
        "month": sess.month,
        "items": items,
        "totals": {
            "files": len(items),
            "included": len(kept),
            "set_aside": len(items) - len(kept),
            "cigarettes": sum(i["cigarettes"] or 0 for i in kept),
            "month_notes": sum(1 for i in kept if i["month_note"]),
            "by_vendor": by_vendor,
        },
    }


def _extract_all(paths: list[str], known: vendors.Directory) -> list[inv.Extracted]:
    records = []
    for path in sorted(paths):
        try:
            rec = inv.extract(path, known)
        except Exception as exc:  # one unreadable file must not sink the batch
            rec = inv.Extracted(path)
            rec.notes.append(f"could not read: {exc}")
        records.append(rec)
    return records


def _start(paths: list[str], month: int | None, directory: str, known: vendors.Directory) -> dict:
    records = _extract_all(paths, known)
    sess = Session(records, month or guess_month(records), directory, known)
    return payload(_remember(sess), sess)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "samples": (SAMPLES_DIR / "invoices").is_dir()}


@app.post("/api/sessions")
async def create_session(files: list[UploadFile] = File(...), month: str = Form("")):
    tmp = tempfile.mkdtemp(prefix="excise_")
    saved: list[str] = []
    for up in files:
        name = os.path.basename(up.filename or "")
        data = await up.read()
        if name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    for member in zf.namelist():
                        base = os.path.basename(member)
                        if base.lower().endswith(".pdf") and "MassTaxConnect" not in base:
                            dest = os.path.join(tmp, base)
                            with zf.open(member) as src, open(dest, "wb") as out:
                                shutil.copyfileobj(src, out)
                            saved.append(dest)
            except zipfile.BadZipFile as exc:
                shutil.rmtree(tmp, ignore_errors=True)
                raise HTTPException(400, f"{name} is not a readable zip") from exc
        elif name.lower().endswith(".pdf") and "MassTaxConnect" not in name:
            # MassTaxConnect receipts are stamp purchases: Schedule 1, not A.
            dest = os.path.join(tmp, name)
            with open(dest, "wb") as out:
                out.write(data)
            saved.append(dest)

    if not saved:
        shutil.rmtree(tmp, ignore_errors=True)
        raise HTTPException(400, "No invoice PDFs found in the upload.")
    m = int(month) if month.strip().isdigit() and 1 <= int(month) <= 12 else None
    return _start(saved, m, tmp, vendors.directory())


@app.post("/api/sessions/sample")
def create_sample_session():
    src = SAMPLES_DIR / "invoices"
    pdfs = sorted(src.glob("*.pdf")) if src.is_dir() else []
    if not pdfs:
        raise HTTPException(404, "The sample invoices are not installed.")
    tmp = tempfile.mkdtemp(prefix="excise_sample_")
    saved = [shutil.copy(p, tmp) for p in pdfs]
    # The samples come from fictional vendors, so they are read with those
    # whatever vendor config this server has.
    return _start(saved, SAMPLE_MONTH, tmp, vendors.sample())


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    return payload(sid, _session(sid))


@app.get("/api/sessions/{sid}/page")
def page_image(sid: str, file: str, page: int = 0, dpi: int = 130):
    """One page as a PNG. The page's size in PDF points comes back in headers,
    so the client can place highlight boxes from the parser's coordinates."""
    path = _file_in(_session(sid), file)
    with pymupdf.open(path) as doc:
        if not 0 <= page < len(doc):
            raise HTTPException(404, "page out of range")
        p = doc[page]
        png = p.get_pixmap(dpi=min(max(dpi, 72), 200)).tobytes("png")
        width, height = p.rect.width, p.rect.height
    return Response(
        png,
        media_type="image/png",
        headers={
            "X-Page-Width": f"{width:.2f}",
            "X-Page-Height": f"{height:.2f}",
            "Cache-Control": "private, max-age=600",
        },
    )


@app.get("/api/sessions/{sid}/pdf")
def original_pdf(sid: str, file: str):
    path = _file_in(_session(sid), file)
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=os.path.basename(path),
        content_disposition_type="inline",
    )


@app.post("/api/sessions/{sid}/schedule-a")
def schedule_a(sid: str, template: UploadFile | None = File(None)):
    """Write the included invoices into Schedule A. Without an uploaded
    workbook, the bundled blank Form CT-1 template is used."""
    sess = _session(sid)
    rows = included(sess.reviewed())
    if not rows:
        raise HTTPException(400, "No invoices are included, so there is nothing to write.")

    if template is not None:
        tpl = os.path.join(sess.dir, "_template.xlsx")
        with open(tpl, "wb") as out:
            out.write(template.file.read())
    else:
        tpl = str(SAMPLES_DIR / "form-ct1-template.xlsx")
        if not os.path.exists(tpl):
            raise HTTPException(400, "Choose a Form CT-1 workbook to fill.")

    out_path = os.path.join(sess.dir, "ScheduleA_filled.xlsx")
    try:
        written, kept = inv.write_schedule_a(tpl, rows, out_path, sess.vendors)
    except KeyError as exc:
        raise HTTPException(400, "That workbook has no 'Schedule A' sheet.") from exc

    stamp = dt.date.today().strftime("%Y%m%d")
    return FileResponse(
        out_path,
        filename=f"ScheduleA_filled_{stamp}.xlsx",
        media_type=XLSX,
        headers={"X-Rows-Written": str(written), "X-Rows-Kept": str(kept)},
    )


def _fill_ecig(dump_path: str, tpl_path: str, directory: str) -> FileResponse:
    out_path = os.path.join(directory, "ecigs.xlsx")
    try:
        res = ecig.fill(dump_path, tpl_path, out_path)
    except ecig.EcigError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"Could not fill the template: {exc}") from exc
    check = res["check"]
    printed = check["printed"]
    return FileResponse(
        out_path,
        filename=ecig.output_name(check),
        media_type=XLSX,
        headers={
            "X-Ties": {True: "yes", False: "no", None: "unknown"}[check["ties"]],
            "X-Report-Total": f"{printed['amount']:.2f}" if printed else "",
            "X-Lines-Total": f"{check['amount']:.2f}",
            "X-Filed-Total": f"{check['filed_amount']:.2f}",
            "X-Skipped-Total": f"{check['skipped_amount']:.2f}",
            "X-Outside-Period": str(len(check["outside_period"])),
            "X-Schedule-C": str(res["schedule_c"]),
            "X-Schedule-B2": str(res["schedule_b2"]),
            "X-Skipped": str(res["skipped"]),
            "X-Total": str(res["total"]),
        },
    )


@app.post("/api/ecig")
def ecig_fill(dump: UploadFile = File(...), template: UploadFile | None = File(None)):
    """Fill Schedule C (Massachusetts) and B-2 (other states) from a sales
    export. Without an uploaded workbook, the bundled blank one is used."""
    tmp = tempfile.mkdtemp(prefix="ecig_")
    dump_path = os.path.join(tmp, "export.csv")
    with open(dump_path, "wb") as fh:
        fh.write(dump.file.read())
    if template is not None:
        tpl_path = os.path.join(tmp, "template.xlsx")
        with open(tpl_path, "wb") as fh:
            fh.write(template.file.read())
    else:
        tpl_path = str(SAMPLES_DIR / "ecig-template.xlsx")
    return _fill_ecig(dump_path, tpl_path, tmp)


@app.post("/api/ecig/sample")
def ecig_sample():
    dump_path = SAMPLES_DIR / "ecig-sales-export.csv"
    if not dump_path.exists():
        raise HTTPException(404, "The sample export is not installed.")
    return _fill_ecig(
        str(dump_path),
        str(SAMPLES_DIR / "ecig-template.xlsx"),
        tempfile.mkdtemp(prefix="ecig_sample_"),
    )


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port)


def main() -> None:
    serve(os.environ.get("EXCISE_HOST", "127.0.0.1"), int(os.environ.get("EXCISE_PORT", "8000")))


if __name__ == "__main__":
    main()
