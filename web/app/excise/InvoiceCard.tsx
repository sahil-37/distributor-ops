"use client";

import { useEffect, useState } from "react";

import { API, FIELD_LABELS, type Invoice, num, reason, usDate } from "./types";

type PageImage = { url: string; width: number; height: number };

/** One invoice: a summary row that opens into the page it was read from,
 * with every extracted value boxed where the parser found it. */
export default function InvoiceCard({ session, item }: { session: string; item: Invoice }) {
  const [open, setOpen] = useState(false);
  const aside = item.status !== "ok";
  const tone = item.status === "review" ? "is-stop" : aside || item.month_note ? "is-warn" : "";

  return (
    <article className={`inv ${tone} ${open ? "is-open" : ""}`}>
      <button
        type="button"
        className="inv-head"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="caret" aria-hidden="true">
          ›
        </span>
        <span>
          <span className="f-k">{aside ? item.vendor : "Invoice"}</span>
          <span className={`f-v ${item.invoice_no ? "" : "is-none"}`}>
            {item.invoice_no ?? "not found"}
          </span>
          {aside ? (
            <span className="f-why">{reason(item)}</span>
          ) : (
            <span className="f-file">{item.file}</span>
          )}
        </span>
        <span className="hide-sm">
          <span className="f-k">Invoice date</span>
          <span className={`f-v ${item.invoice_date ? "" : "is-none"}`}>
            {usDate(item.invoice_date) ?? "—"}
          </span>
        </span>
        <span className="hide-sm">
          <span className="f-k">Received</span>
          <span className={`f-v ${item.received_date ? "" : "is-none"}`}>
            {usDate(item.received_date) ?? "—"}
          </span>
        </span>
        <span>
          <span className="f-k">Cigarettes</span>
          <span className={`f-v is-qty ${item.cigarettes ? "" : "is-none"}`}>
            {num(item.cigarettes)}
          </span>
        </span>
        <span
          className={`status ${item.status === "ok" ? "is-ok" : item.status === "review" ? "is-review" : ""}`}
        >
          {item.status_label}
        </span>
      </button>
      {open ? <InvoiceDetail session={session} item={item} /> : null}
    </article>
  );
}

function InvoiceDetail({ session, item }: { session: string; item: Invoice }) {
  // Open on the page the cigarette total came from: that is the number filed.
  const [page, setPage] = useState(item.sources.cigarettes?.page ?? 0);
  const [img, setImg] = useState<PageImage | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let url = "";
    setImg(null);
    setFailed(false);
    const qs = new URLSearchParams({ file: item.file, page: String(page) });
    fetch(`${API}/sessions/${session}/page?${qs}`)
      .then(async (res) => {
        if (!res.ok) throw new Error();
        const width = Number(res.headers.get("x-page-width") ?? 612);
        const height = Number(res.headers.get("x-page-height") ?? 792);
        url = URL.createObjectURL(await res.blob());
        if (!cancelled) setImg({ url, width, height });
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [session, item.file, page]);

  const notes: { tone: string; text: string }[] = [];
  if (item.status !== "ok") notes.push({ tone: "is-warn", text: reason(item) });
  if (item.month_note && item.status === "ok") notes.push({ tone: "is-warn", text: item.month_note });
  for (const n of item.notes) {
    // The reason above already says it is a credit memo, and which invoice.
    if (notes.some((x) => x.text === n) || n.startsWith("CREDIT:")) continue;
    notes.push({ tone: /CREDIT|disagrees|could not|error/i.test(n) ? "is-stop" : "", text: n });
  }

  const marks = Object.entries(item.sources).filter(([, s]) => s.page === page);
  const pdfUrl = `${API}/sessions/${session}/pdf?${new URLSearchParams({ file: item.file })}`;

  return (
    <div className="inv-body">
      {notes.length ? (
        <div className="notes">
          {notes.map((n) => (
            <div key={n.text} className={`note ${n.tone}`}>
              {n.text}
            </div>
          ))}
        </div>
      ) : null}

      <div className="viewer-bar">
        <div className="legend">
          {marks.length ? (
            <>
              <span className="swatch" aria-hidden="true" />
              <span>Read from the boxed text:</span>
              {marks.map(([field]) => (
                <span key={field} className="chip">
                  {FIELD_LABELS[field] ?? field}
                </span>
              ))}
            </>
          ) : (
            <span>Nothing was read from this page.</span>
          )}
        </div>
        {item.pages > 1 ? (
          <div className="pager-mini">
            <button
              type="button"
              className="ui-btn ui-btn-quiet"
              disabled={page === 0}
              onClick={() => setPage((p) => p - 1)}
            >
              ‹ Prev
            </button>
            <span>
              Page {page + 1} of {item.pages}
            </span>
            <button
              type="button"
              className="ui-btn ui-btn-quiet"
              disabled={page === item.pages - 1}
              onClick={() => setPage((p) => p + 1)}
            >
              Next ›
            </button>
          </div>
        ) : null}
      </div>

      <div className="stage-wrap">
        <div className="stage">
          {img ? (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={img.url} alt={`${item.file}, page ${page + 1}`} />
              {/* Boxes are placed from the PDF's own point coordinates, scaled
                  to the rendered page, so each lands on the exact text read. */}
              {marks.map(([field, s]) => {
                const [x0, y0, x1, y1] = s.bbox;
                const pad = 1.5;
                return (
                  <div
                    key={field}
                    className="box"
                    data-label={FIELD_LABELS[field] ?? field}
                    style={{
                      left: `${((x0 - pad) / img.width) * 100}%`,
                      top: `${((y0 - pad) / img.height) * 100}%`,
                      width: `${((x1 - x0 + 2 * pad) / img.width) * 100}%`,
                      height: `${((y1 - y0 + 2 * pad) / img.height) * 100}%`,
                    }}
                  />
                );
              })}
            </>
          ) : (
            <div className="stage-loading">{failed ? "Could not load this page." : "Loading page…"}</div>
          )}
        </div>
      </div>

      <div className="viewer-foot">
        <a className="ui-link" href={pdfUrl} target="_blank" rel="noopener noreferrer">
          Open the original PDF ↗
        </a>
      </div>
    </div>
  );
}
