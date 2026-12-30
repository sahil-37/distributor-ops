"use client";

import { useState } from "react";

import { API, errorText, fileName, saveBlob } from "./types";

type Result = {
  name: string;
  blob: Blob;
  c: number;
  b2: number;
  skipped: number;
  total: number;
  ties: "yes" | "no" | "unknown";
  reportTotal: number;
  linesTotal: number;
  filedTotal: number;
  skippedTotal: number;
  outside: number;
};

const usd = (n: number) => n.toLocaleString("en-US", { style: "currency", currency: "USD" });

/** E-cigarettes: a sales export in, Schedules C and B-2 out. */
export default function EcigPanel({ samples }: { samples: boolean }) {
  const [dump, setDump] = useState<File | null>(null);
  const [template, setTemplate] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);

  async function run(sample: boolean) {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      let res: Response;
      if (sample) {
        res = await fetch(`${API}/ecig/sample`, { method: "POST" });
      } else {
        const fd = new FormData();
        fd.append("dump", dump as File);
        if (template) fd.append("template", template);
        res = await fetch(`${API}/ecig`, { method: "POST", body: fd });
      }
      if (!res.ok) throw new Error(await errorText(res));
      const blob = await res.blob();
      const r: Result = {
        name: fileName(res, "ecigs.xlsx"),
        blob,
        c: Number(res.headers.get("x-schedule-c") ?? 0),
        b2: Number(res.headers.get("x-schedule-b2") ?? 0),
        skipped: Number(res.headers.get("x-skipped") ?? 0),
        total: Number(res.headers.get("x-total") ?? 0),
        ties: (res.headers.get("x-ties") ?? "unknown") as Result["ties"],
        reportTotal: Number(res.headers.get("x-report-total") ?? 0),
        linesTotal: Number(res.headers.get("x-lines-total") ?? 0),
        filedTotal: Number(res.headers.get("x-filed-total") ?? 0),
        skippedTotal: Number(res.headers.get("x-skipped-total") ?? 0),
        outside: Number(res.headers.get("x-outside-period") ?? 0),
      };
      setResult(r);
      saveBlob(blob, r.name);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ui-panel" aria-label="E-cigarettes">
      <div className="files">
        <label className="file-pick">
          <input type="file" accept=".csv" onChange={(e) => setDump(e.target.files?.[0] ?? null)} />
          <strong>Sales export (.csv)</strong>
          {dump ? (
            <span className="is-chosen">{dump.name}</span>
          ) : (
            <span>The month&rsquo;s customer sales report, exported without a header row.</span>
          )}
        </label>
        <label className="file-pick">
          <input
            type="file"
            accept=".xlsx"
            onChange={(e) => setTemplate(e.target.files?.[0] ?? null)}
          />
          <strong>Return workbook (optional)</strong>
          {template ? (
            <span className="is-chosen">{template.name}</span>
          ) : (
            <span>Your e-cigarette return workbook. Without one, a blank template is used.</span>
          )}
        </label>
      </div>

      <div className="intake-row">
        {samples ? (
          <button type="button" className="ui-link" disabled={busy} onClick={() => run(true)}>
            Try it with a sample export
          </button>
        ) : null}
        <div className="spacer" />
        <button
          type="button"
          className="ui-btn ui-btn-primary"
          disabled={!dump || busy}
          onClick={() => run(false)}
        >
          Fill schedules
        </button>
      </div>

      {busy ? (
        <div className="ex-busy">
          <span className="spinner" /> Filling the schedules…
        </div>
      ) : null}
      {error ? <div className="ex-error">{error}</div> : null}

      {result ? (
        <div className={`result${result.ties === "no" ? " is-stop" : ""}`}>
          <h3>
            {result.ties === "no"
              ? `Check before filing. ${result.name} was filled from an incomplete export.`
              : `Done. ${result.name} has been downloaded.`}
          </h3>
          <div className="result-figures">
            <div>
              <span className="sum-k">Schedule C · Massachusetts</span>
              <span className="sum-v">{result.c} rows</span>
            </div>
            <div>
              <span className="sum-k">Schedule B-2 · other states</span>
              <span className="sum-v">{result.b2} rows</span>
            </div>
            {result.skipped ? (
              <div>
                <span className="sum-k">Skipped · no state</span>
                <span className="sum-v is-warn">{result.skipped}</span>
              </div>
            ) : null}
          </div>
          {result.ties === "yes" ? (
            <p className="note">
              <strong>Ties to the report.</strong> {usd(result.filedTotal)} filed
              {result.skipped ? ` + ${usd(result.skippedTotal)} skipped` : ""} ={" "}
              {usd(result.reportTotal)}, the export&rsquo;s own grand total.
            </p>
          ) : null}
          {result.ties === "no" ? (
            <p className="note is-stop" role="alert">
              <strong>Does not tie. Export it again before filing.</strong> The lines add up to{" "}
              {usd(result.linesTotal)}, but the report&rsquo;s own total is {usd(result.reportTotal)}.
            </p>
          ) : null}
          {result.ties === "unknown" ? (
            <p className="note is-warn">
              This export prints no grand total, so the lines could not be checked against it.
            </p>
          ) : null}
          {result.outside ? (
            <p className="note is-warn">
              {result.outside} {result.outside === 1 ? "line is" : "lines are"} dated outside the
              report&rsquo;s own period.
            </p>
          ) : null}
          <button
            type="button"
            className="ui-btn ui-btn-quiet"
            onClick={() => saveBlob(result.blob, result.name)}
          >
            Download again
          </button>
        </div>
      ) : null}

      <div className="howto">
        <div>
          <h3>Split by state</h3>
          <p>Massachusetts sales go to Schedule C; every other state to Schedule B-2.</p>
        </div>
        <div>
          <h3>Checked against its own total</h3>
          <p>Every line is added up and compared with the grand total the report prints.</p>
        </div>
        <div>
          <h3>Hand-filled schedules untouched</h3>
          <p>A-1, A-2 and the other sheets pass through exactly as they came in.</p>
        </div>
      </div>
    </section>
  );
}
