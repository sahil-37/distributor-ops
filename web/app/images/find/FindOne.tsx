"use client";

import { type FormEvent, useEffect, useState } from "react";

import { type Run, STEPS, stepText } from "./run";
import UploadOne from "./UploadOne";

const POLL_MS = 1000;

/** One typed description in, one watermarked photo out. */
export default function FindOne() {
  const [name, setName] = useState("");
  const [pack, setPack] = useState("");
  const [size, setSize] = useState("");
  const [item, setItem] = useState("");
  const [runId, setRunId] = useState("");
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const busy = run?.status === "running";

  useEffect(() => {
    if (!runId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const res = await fetch(`/api/find/${runId}`);
        const next = (await res.json()) as Run;
        if (stopped) return;
        setRun(next);
        if (next.status !== "running") return;
      } catch {
        // a missed poll is retried
      }
      if (!stopped) timer = setTimeout(poll, POLL_MS);
    }
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [runId]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setRunId("");
    setRun({ status: "running", step: "search", found: null, matched: null });
    try {
      const res = await fetch("/api/find", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, pack, size }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error ?? "Could not start the search.");
      setRunId(body.run_id);
    } catch (err) {
      setRun(null);
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const current = run ? STEPS.indexOf(run.step) : -1;

  return (
    <section className="ui-panel" aria-label="One product">
      <form onSubmit={submit} className="find-form">
        <label className="find-field is-wide">
          <span>Product description</span>
          <input
            name="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="GATORADE 20OZ COOL BLUE"
            autoComplete="off"
            required
          />
        </label>
        <label className="find-field">
          <span>Pack (optional)</span>
          <input
            name="pack"
            value={pack}
            onChange={(e) => setPack(e.target.value)}
            placeholder="24"
            inputMode="numeric"
            autoComplete="off"
          />
        </label>
        <label className="find-field">
          <span>Size (optional)</span>
          <input
            name="size"
            value={size}
            onChange={(e) => setSize(e.target.value)}
            placeholder="20 OZ"
            autoComplete="off"
          />
        </label>
        <label className="find-field">
          <span>Item number</span>
          <input
            name="number"
            value={item}
            onChange={(e) => setItem(e.target.value)}
            placeholder="90008"
            autoComplete="off"
          />
        </label>
        <button type="submit" className="ui-btn ui-btn-primary" disabled={busy || !name.trim()}>
          Find image
        </button>
      </form>

      {error ? <div className="ex-error">{error}</div> : null}

      {busy && run ? (
        <ol className="find-steps" aria-live="polite">
          {STEPS.map((s, i) => (
            <li key={s} className={i < current ? "is-done" : i === current ? "is-now" : ""}>
              <span className="find-mark">
                {i < current ? "✓" : i === current ? <span className="spinner" /> : null}
              </span>
              {stepText(s, run)}
            </li>
          ))}
        </ol>
      ) : null}

      {run?.status === "done" ? (
        <div className="find-result">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`/api/find/${runId}/image`} alt={name} width={420} height={420} />
          <div>
            <h2>{run.check ? "Check this one before you upload it" : "Ready to upload"}</h2>
            <dl className="find-facts">
              <div>
                <dt>Product</dt>
                <dd>{run.seen?.variant || "Not readable"}</dd>
              </div>
              <div>
                <dt>Size on the label</dt>
                <dd>{run.seen?.size || "Not readable"}</dd>
              </div>
              <div>
                <dt>Shown in the photo</dt>
                <dd>
                  {run.seen?.pack == null
                    ? "Pack count not readable"
                    : run.seen.pack === 1
                      ? "Single unit"
                      : `Pack of ${run.seen.pack}`}
                </dd>
              </div>
            </dl>
            {run.flags?.map((f) => (
              <p key={f.label} className="note is-warn">
                <strong>{f.label}.</strong> {f.why}
              </p>
            ))}
            <UploadOne key={runId} runId={runId} item={item} />
          </div>
        </div>
      ) : null}

      {run?.status === "none" ? (
        <div className="ex-error" role="status">
          <strong>No photo was good enough.</strong> Add the brand, flavour or size to the
          description and try again.
        </div>
      ) : null}
      {run?.status === "error" ? (
        <div className="ex-error">The search stopped: {run.reason || "unknown error"}</div>
      ) : null}
    </section>
  );
}
