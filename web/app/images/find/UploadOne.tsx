"use client";

import { useEffect, useState } from "react";

import type { Upload } from "@/lib/findQueue";

type Info = { name: string | null; upload: Upload | null; uploader: boolean };

const POLL_MS = 3000;

/** Send one found photo to the OMS: item number, confirm, then its progress. */
export default function UploadOne({ runId, item: typed }: { runId: string; item: string }) {
  const [item, setItem] = useState(typed);
  const [info, setInfo] = useState<Info | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const state = info?.upload?.state;

  async function call(init?: RequestInit) {
    const res = await fetch(`/api/find/${runId}/upload?item=${encodeURIComponent(item.trim())}`, init);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error ?? "Something went wrong.");
    return data;
  }

  async function run(work: () => Promise<void>) {
    setError("");
    try {
      await work();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    if (state !== "queued") return;
    const timer = setInterval(() => void call().then(setInfo).catch(() => {}), POLL_MS);
    return () => clearInterval(timer);
  });

  if (state === "queued")
    return (
      <p className="note">
        <span className="spinner" /> <strong>Uploading to the OMS.</strong>
        {info?.uploader ? "" : " It will go as soon as the uploader is running."}
      </p>
    );
  if (state === "done")
    return (
      <p className="find-good" role="status">
        ✓ Uploaded to the OMS, item {item}
      </p>
    );

  return (
    <div className="find-upload">
      {state === "failed" ? (
        <div className="ex-error">The upload failed: {info?.upload?.error}</div>
      ) : null}
      {error ? <div className="ex-error">{error}</div> : null}
      {asking ? (
        <div className="note is-warn">
          <strong>
            Put this photo on item {item}
            {info?.name ? `, ${info.name}` : ""}?
          </strong>{" "}
          It goes on the live store and replaces any photo there.
          <div className="find-confirm">
            <button
              type="button"
              className="ui-btn ui-btn-primary"
              onClick={() =>
                run(async () => {
                  await call({
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ item: item.trim() }),
                  });
                  setAsking(false);
                  setInfo(await call());
                })
              }
            >
              Upload now
            </button>
            <button type="button" className="ui-link" onClick={() => setAsking(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <form
          className="find-send"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              setInfo(await call());
              setAsking(true);
            });
          }}
        >
          <label className="find-field">
            <span>Item number</span>
            <input value={item} onChange={(e) => setItem(e.target.value)} name="item" autoComplete="off" />
          </label>
          <button type="submit" className="ui-btn ui-btn-primary" disabled={!item.trim()}>
            Upload to OMS
          </button>
        </form>
      )}
    </div>
  );
}
