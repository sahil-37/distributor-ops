"use client";

import { useState } from "react";

import { API, errorText, fileName, saveBlob } from "./types";

type Result = { name: string; blob: Blob; c: number; b2: number; skipped: number; total: number };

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
        <div className="result">
          <h3>Done. {result.name} has been downloaded.</h3>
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
          <h3>Numbers stay numbers</h3>
          <p>Quantities and prices are written as numbers, so the schedule totals add up.</p>
        </div>
        <div>
          <h3>Hand-filled schedules untouched</h3>
          <p>A-1, A-2 and the other sheets pass through exactly as they came in.</p>
        </div>
      </div>
    </section>
  );
}
