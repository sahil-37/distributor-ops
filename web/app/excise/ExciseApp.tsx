"use client";

import { useEffect, useRef, useState } from "react";

import EcigPanel from "./EcigPanel";
import InvoiceCard from "./InvoiceCard";
import {
  API,
  errorText,
  fileName,
  type Invoice,
  MONTHS,
  num,
  saveBlob,
  type Session,
} from "./types";

type Health = "checking" | "up" | "down";

export default function ExciseApp({ startWithSample }: { startWithSample: boolean }) {
  const [tab, setTab] = useState<"cig" | "ecig">("cig");
  const [health, setHealth] = useState<Health>("checking");
  const [samples, setSamples] = useState(false);
  const [data, setData] = useState<Session | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [exported, setExported] = useState("");
  const started = useRef(false);

  useEffect(() => {
    fetch(`${API}/health`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((h) => {
        setHealth("up");
        setSamples(Boolean(h.samples));
        if (startWithSample && h.samples && !started.current) {
          started.current = true;
          void loadSample();
        }
      })
      .catch(() => setHealth("down"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function call(label: string, run: () => Promise<Response>) {
    setBusy(label);
    setError("");
    setExported("");
    try {
      const res = await run();
      if (!res.ok) throw new Error(await errorText(res));
      setData(await res.json());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }

  function loadSample() {
    return call("Reading the sample invoices…", () =>
      fetch(`${API}/sessions/sample`, { method: "POST" }),
    );
  }

  function extract(files: File[], month: string) {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("month", month);
    return call(`Reading ${files.length} file${files.length === 1 ? "" : "s"}…`, () =>
      fetch(`${API}/sessions`, { method: "POST", body: fd }),
    );
  }

  async function exportScheduleA(template: File | null) {
    if (!data) return;
    setError("");
    setExported("");
    const fd = new FormData();
    if (template) fd.append("template", template);
    try {
      const res = await fetch(`${API}/sessions/${data.session}/schedule-a`, {
        method: "POST",
        body: fd,
      });
      if (!res.ok) throw new Error(await errorText(res));
      const name = fileName(res, "ScheduleA_filled.xlsx");
      saveBlob(await res.blob(), name);
      const rows = res.headers.get("x-rows-written");
      const kept = Number(res.headers.get("x-rows-kept") ?? 0);
      setExported(
        `Downloaded ${name}: ${rows} invoice rows written to Schedule A` +
          (kept ? `, ${kept} hand-entered row${kept === 1 ? "" : "s"} kept.` : "."),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <>
      {health === "down" ? (
        <div className="ex-error" style={{ marginTop: 0, marginBottom: 24 }}>
          The excise service is not running. Start it with <code>excise serve</code> (or{" "}
          <code>make dev</code>), then reload this page.
        </div>
      ) : null}

      <div className="ex-tabs" role="tablist" aria-label="Return">
        <button
          type="button"
          role="tab"
          className="ex-tab"
          aria-selected={tab === "cig"}
          onClick={() => setTab("cig")}
        >
          Cigarettes
        </button>
        <button
          type="button"
          role="tab"
          className="ex-tab"
          aria-selected={tab === "ecig"}
          onClick={() => setTab("ecig")}
        >
          E-cigarettes
        </button>
      </div>

      {tab === "ecig" ? (
        <EcigPanel samples={samples} />
      ) : data ? (
        <Results
          data={data}
          exported={exported}
          error={error}
          onExport={exportScheduleA}
          onReset={() => {
            setData(null);
            setError("");
            setExported("");
          }}
        />
      ) : (
        <Intake
          busy={busy}
          error={error}
          samples={samples}
          disabled={health !== "up"}
          onExtract={extract}
          onSample={loadSample}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------------------

function Intake({
  busy,
  error,
  samples,
  disabled,
  onExtract,
  onSample,
}: {
  busy: string;
  error: string;
  samples: boolean;
  disabled: boolean;
  onExtract: (files: File[], month: string) => void;
  onSample: () => void;
}) {
  const [files, setFiles] = useState<File[]>([]);
  const [month, setMonth] = useState("");
  const [hot, setHot] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const pick = (list: FileList | null) =>
    setFiles([...(list ?? [])].filter((f) => /\.(pdf|zip)$/i.test(f.name)));

  return (
    <section className="ui-panel" aria-label="Cigarette invoices">
      <div
        className={`drop ${hot ? "is-hot" : ""}`}
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            input.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setHot(true);
        }}
        onDragLeave={() => setHot(false)}
        onDrop={(e) => {
          e.preventDefault();
          setHot(false);
          pick(e.dataTransfer.files);
        }}
      >
        <div className="drop-icon" aria-hidden="true">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
            <path d="M14 3v5h5M12 18v-6M9 15l3-3 3 3" />
          </svg>
        </div>
        <strong>Drop this month&rsquo;s invoice PDFs here</strong>
        <p>or click to choose files. A .zip of invoices works too.</p>
        <input
          ref={input}
          type="file"
          multiple
          accept=".pdf,.zip"
          hidden
          onChange={(e) => pick(e.target.files)}
        />
      </div>

      <div className="intake-row">
        <label className="field">
          Filing month
          <select className="select" value={month} onChange={(e) => setMonth(e.target.value)}>
            <option value="">Detect from the invoices</option>
            {MONTHS.map((m, i) => (
              <option key={m} value={String(i + 1)}>
                {m}
              </option>
            ))}
          </select>
        </label>
        {samples ? (
          <button type="button" className="ui-link" disabled={!!busy || disabled} onClick={onSample}>
            Try it with the sample month
          </button>
        ) : null}
        <div className="spacer" />
        {files.length ? (
          <span className="picked">
            {files.length} file{files.length === 1 ? "" : "s"} ready
          </span>
        ) : null}
        <button
          type="button"
          className="ui-btn ui-btn-primary"
          disabled={!files.length || !!busy || disabled}
          onClick={() => onExtract(files, month)}
        >
          Read invoices
        </button>
      </div>

      {busy ? (
        <div className="ex-busy">
          <span className="spinner" /> {busy}
        </div>
      ) : null}
      {error ? <div className="ex-error">{error}</div> : null}

      <div className="howto">
        <div>
          <h3>
            <span className="step-n">1</span> Read
          </h3>
          <p>Vendor, invoice number, dates and cigarette count, found by their position on the page.</p>
        </div>
        <div>
          <h3>
            <span className="step-n">2</span> Check
          </h3>
          <p>Credit memos, duplicates, fee-only documents and other months are set aside, each with its reason.</p>
        </div>
        <div>
          <h3>
            <span className="step-n">3</span> Fill
          </h3>
          <p>Schedule A of Form CT-1 is written for you. Nothing is sent anywhere.</p>
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------

function Results({
  data,
  exported,
  error,
  onExport,
  onReset,
}: {
  data: Session;
  exported: string;
  error: string;
  onExport: (template: File | null) => void;
  onReset: () => void;
}) {
  const tpl = useRef<HTMLInputElement>(null);
  const t = data.totals;

  const groups = new Map<string, Invoice[]>();
  for (const it of data.items.filter((i) => i.status === "ok")) {
    groups.set(it.vendor, [...(groups.get(it.vendor) ?? []), it]);
  }
  const vendors = [...groups.keys()].sort();
  const aside = data.items.filter((i) => i.status !== "ok");

  return (
    <>
      <div className="summary">
        <div>
          <span className="sum-k">Filing month</span>
          <span className="sum-v">{data.month ? MONTHS[data.month - 1] : "—"}</span>
        </div>
        <div>
          <span className="sum-k">Included</span>
          <span className="sum-v">
            {t.included} <small>of {t.files}</small>
          </span>
        </div>
        <div>
          <span className="sum-k">Cigarettes</span>
          <span className="sum-v">{num(t.cigarettes)}</span>
        </div>
        <div>
          <span className="sum-k">Set aside</span>
          <span className={`sum-v ${t.set_aside ? "is-warn" : ""}`}>{t.set_aside}</span>
        </div>
        <div className="sum-actions">
          <button type="button" className="ui-btn ui-btn-quiet" onClick={onReset}>
            Start over
          </button>
          <button type="button" className="ui-btn ui-btn-quiet" onClick={() => tpl.current?.click()}>
            Fill my workbook…
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-primary"
            disabled={!t.included}
            onClick={() => onExport(null)}
          >
            Download Schedule A
          </button>
          <input
            ref={tpl}
            type="file"
            accept=".xlsx"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) onExport(f);
            }}
          />
        </div>
      </div>
      {exported ? <p className="export-note">{exported}</p> : null}
      {error ? <div className="ex-error">{error}</div> : null}

      {vendors.map((v) => {
        const rows = groups.get(v) ?? [];
        return (
          <section key={v} className="vgroup">
            <div className="vhead">
              <h2>{v}</h2>
              <span className="vmeta">
                {rows.length} invoice{rows.length === 1 ? "" : "s"} ·{" "}
                {num(rows.reduce((a, r) => a + (r.cigarettes ?? 0), 0))} cigarettes
              </span>
            </div>
            {rows.map((it) => (
              <InvoiceCard key={it.file} session={data.session} item={it} />
            ))}
          </section>
        );
      })}

      {aside.length ? (
        <section className="vgroup is-aside">
          <div className="vhead">
            <h2>Set aside</h2>
            <span className="vmeta">
              {aside.length} document{aside.length === 1 ? "" : "s"} not on the return
            </span>
          </div>
          <p className="vintro">
            Nothing is dropped silently. Open any of these to see the page and the reason.
          </p>
          {aside.map((it) => (
            <InvoiceCard key={it.file} session={data.session} item={it} />
          ))}
        </section>
      ) : null}
    </>
  );
}
