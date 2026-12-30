"use client";

import { useCallback, useEffect, useState } from "react";

import {
  type Counts,
  type Entry,
  type ListRow,
  PAGE_SIZE,
  type Queue,
  QUEUES,
  type Upload,
} from "@/lib/findQueue";

import { type Run, stepText } from "./run";

type Item = ListRow & { queue: Queue; entry?: Entry; run: Run | null; upload?: Upload };
type Page = {
  file: string;
  skipped: { row: number; text: string; why: string }[];
  total: number;
  counts: Counts;
  sendable: number; // good to go, with an item number to send it to
  uploader: boolean;
  paused: string;
  page: number;
  pages: number;
  items: Item[];
};
type Summary = { id: string; file: string; created: number; total: number; counts: Counts };

const LABEL: Record<Queue, string> = {
  new: "Not started",
  working: "In progress",
  good: "Good to go",
  check: "Check first",
  none: "No photo",
  uploading: "Uploading",
  uploaded: "Uploaded",
};
const POLL_MS = 2000;
const plural = (n: number, word: string) =>
  `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

async function call(url: string, init?: RequestInit) {
  const res = await fetch(url, init);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error ?? "Something went wrong.");
  return data;
}
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** Product lists in; each product moves through the queues until its photo is good to go. */
export default function FindList({
  listId,
  onList,
}: {
  listId: string;
  onList: (id: string) => void;
}) {
  return listId ? (
    <OneList key={listId} listId={listId} onBack={() => onList("")} />
  ) : (
    <AllLists onList={onList} />
  );
}

function AllLists({ onList }: { onList: (id: string) => void }) {
  const [lists, setLists] = useState<Summary[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    call("/api/find-list").then((d) => setLists(d.lists)).catch((e) => setError(message(e)));
  }, []);

  async function upload(file: File) {
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      onList((await call("/api/find-list", { method: "POST", body })).list_id);
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }

  return (
    <section className="ui-panel" aria-label="A list">
      <label className="file-pick">
        <input
          type="file"
          accept=".csv,.xlsx"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = ""; // so the same file can be chosen again after a fix
            if (file) void upload(file);
          }}
        />
        <strong>{busy ? "Reading the list…" : "Upload a product list (.xlsx or .csv)"}</strong>
        <span>It needs a Description column. Item Number, Pack and Size are used if they are there.</span>
      </label>
      {error ? <div className="ex-error">{error}</div> : null}
      {lists.length ? (
        <div className="find-table find-lists">
          <h2>Your lists</h2>
          <table>
            <thead>
              <tr>
                <th>List</th>
                <th>Uploaded</th>
                <th>Products</th>
                {QUEUES.map((q) => (
                  <th key={q}>{LABEL[q]}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {lists.map((l) => (
                <tr key={l.id}>
                  <td>
                    <button type="button" className="ui-link" onClick={() => onList(l.id)}>
                      {l.file}
                    </button>
                  </td>
                  <td>
                    {new Date(l.created * 1000).toLocaleString("en-US", {
                      month: "short",
                      day: "numeric",
                      hour: "numeric",
                      minute: "2-digit",
                    })}
                  </td>
                  <td>{l.total.toLocaleString("en-US")}</td>
                  {QUEUES.map((q) => (
                    <td key={q} className={l.counts[q] ? `find-${q}` : "find-new"}>
                      {l.counts[q].toLocaleString("en-US")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

/** The product's tag, and what the checks noticed. */
function Status({ item }: { item: Item }) {
  const { queue, run, entry, upload } = item;
  const why =
    queue === "check"
      ? run?.flags?.map((f) => f.label).join(", ")
      : queue === "none"
        ? entry?.decision === "reject"
          ? "You rejected the photo"
          : run?.status === "none"
            ? "Nothing passed the checks"
            : "Stopped by an error"
        : queue === "good"
          ? upload?.state === "failed"
            ? `Upload failed: ${upload.error}`
            : !item.id
              ? "Needs an item number to upload"
              : entry?.decision === "use"
                ? "Checked by you"
                : ""
          : queue === "working"
            ? run
              ? stepText(run.step, run)
              : "Waiting its turn"
            : "";
  return (
    <>
      <span className={`find-${queue}`}>
        {(queue === "working" && run) || queue === "uploading" ? <span className="spinner" /> : null}
        {LABEL[queue]}
      </span>
      {why ? <span className="find-why">{why}</span> : null}
    </>
  );
}

function OneList({ listId, onBack }: { listId: string; onBack: () => void }) {
  const [data, setData] = useState<Page | null>(null);
  const [queue, setQueue] = useState<Queue | "all">("all");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [retry, setRetry] = useState<{ row: number; name: string } | null>(null);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);

  const load = useCallback(
    () => call(`/api/find-list/${listId}?${new URLSearchParams({ queue, q, page: String(page) })}`),
    [listId, queue, q, page],
  );

  const working = Boolean(data?.counts.working || data?.counts.uploading);
  useEffect(() => {
    let stopped = false;
    const refresh = () =>
      load()
        .then((d) => !stopped && setData(d))
        .catch((e) => !stopped && setError(message(e)));
    void refresh();
    const timer = working ? setInterval(refresh, POLL_MS) : undefined;
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [load, working]);

  async function act(body: object) {
    setError("");
    try {
      await call(`/api/find-list/${listId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setPicked(new Set());
      setRetry(null);
      setAsking(false);
      setData(await load());
    } catch (err) {
      setError(message(err));
    }
  }

  function show(next: Queue | "all") {
    setQueue(next);
    setPage(1);
    setPicked(new Set());
  }

  function toggle(row: number) {
    const next = new Set(picked);
    if (!next.delete(row)) next.add(row);
    setPicked(next);
  }

  const back = (
    <button type="button" className="ui-link" onClick={onBack}>
      ← All lists
    </button>
  );
  if (!data)
    return (
      <section className="ui-panel" aria-label="A list">
        {back}
        {error ? <div className="ex-error">{error}</div> : null}
      </section>
    );

  const { counts } = data;
  const next = Math.min(counts.new, PAGE_SIZE);
  const allNext = next === counts.new;

  return (
    <section className="ui-panel" aria-label="A list">
      {back}
      <div className="find-bar">
        <h2>{data.file}</h2>
        {picked.size ? (
          <button
            type="button"
            className="ui-btn ui-btn-primary"
            onClick={() => act({ action: "find", rows: [...picked] })}
          >
            Find images for {picked.size} picked
          </button>
        ) : next ? (
          <button
            type="button"
            className={`ui-btn ${data.sendable ? "ui-btn-quiet" : "ui-btn-primary"}`}
            onClick={() => act({ action: "find", next: true })}
          >
            {allNext ? `Find images for ${plural(next, "product")}` : `Find images for the next ${next}`}
          </button>
        ) : null}
        {data.sendable && !asking ? (
          <button type="button" className="ui-btn ui-btn-primary" onClick={() => setAsking(true)}>
            Upload {data.sendable.toLocaleString("en-US")} to OMS
          </button>
        ) : null}
      </div>
      {asking && data.sendable ? (
        <div className="note is-warn">
          <strong>Upload {plural(data.sendable, "photo")} to the OMS?</strong> They go on the live
          store and replace any photo already there.
          <div className="find-confirm">
            <button
              type="button"
              className="ui-btn ui-btn-primary"
              onClick={() => act({ action: "upload" })}
            >
              Upload now
            </button>
            <button type="button" className="ui-link" onClick={() => setAsking(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {data.uploader ? null : (
        <p className="note is-warn">
          <strong>The uploader is not running.</strong> These photos will go as soon as it is
          started.
        </p>
      )}

      {error ? <div className="ex-error">{error}</div> : null}
      {data.paused ? (
        <p className="note is-warn">
          <strong>The queue has stopped.</strong> {data.paused}{" "}
          <button type="button" className="ui-link" onClick={() => act({ action: "resume" })}>
            Carry on
          </button>
        </p>
      ) : null}
      {data.skipped.length ? (
        <details className="find-skipped">
          <summary>{plural(data.skipped.length, "row")} left out</summary>
          <ul>
            {data.skipped.map((s) => (
              <li key={s.row}>
                Row {s.row}
                {s.text ? ` (${s.text})` : ""}: {s.why}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      <div className="find-queues">
        {(["all", ...QUEUES] as const).map((k) => (
          <button key={k} type="button" className="seg" data-on={queue === k} onClick={() => show(k)}>
            {k === "all" ? "All" : LABEL[k]}{" "}
            <span className="seg-n">
              {(k === "all" ? data.total : counts[k]).toLocaleString("en-US")}
            </span>
          </button>
        ))}
        <input
          type="search"
          value={q}
          placeholder="Search this list"
          aria-label="Search this list"
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
        />
      </div>

      <div className="find-table">
        <table>
          <thead>
            <tr>
              <th aria-label="Pick" />
              <th>Photo</th>
              <th>Item</th>
              <th>Description</th>
              <th>Pack</th>
              <th>Size</th>
              <th>Status</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.row}>
                <td>
                  {i.queue === "new" ? (
                    <input
                      type="checkbox"
                      checked={picked.has(i.row)}
                      aria-label={`Pick ${i.name}`}
                      onChange={() => toggle(i.row)}
                    />
                  ) : null}
                </td>
                <td>
                  {i.run?.status === "done" ? (
                    <a href={`/api/find/${i.entry?.run_id}/image`} target="_blank" rel="noreferrer">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={`/api/find/${i.entry?.run_id}/image`}
                        alt={i.name}
                        loading="lazy"
                        width={72}
                        height={72}
                      />
                    </a>
                  ) : (
                    <span className="find-blank" />
                  )}
                </td>
                <td>{i.id}</td>
                <td>
                  {retry?.row === i.row ? (
                    <form
                      className="find-retry"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void act({ action: "find", rows: [i.row], name: retry.name });
                      }}
                    >
                      <input
                        autoFocus
                        aria-label="Better description"
                        value={retry.name}
                        onChange={(e) => setRetry({ row: i.row, name: e.target.value })}
                      />
                      <button type="submit" className="ui-link">
                        Search
                      </button>
                    </form>
                  ) : (
                    i.name
                  )}
                </td>
                <td>{i.pack}</td>
                <td>{i.size}</td>
                <td>
                  <Status item={i} />
                </td>
                <td className="find-acts">
                  {i.queue === "check" ? (
                    <button
                      type="button"
                      className="ui-link"
                      onClick={() => act({ action: "use", rows: [i.row] })}
                    >
                      Use it
                    </button>
                  ) : null}
                  {i.queue === "check" || i.queue === "good" ? (
                    <button
                      type="button"
                      className="ui-link"
                      onClick={() => act({ action: "reject", rows: [i.row] })}
                    >
                      Reject
                    </button>
                  ) : null}
                  {i.queue === "none" ? (
                    <button
                      type="button"
                      className="ui-link"
                      onClick={() => setRetry({ row: i.row, name: i.name })}
                    >
                      Try again
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.items.length ? null : <p className="find-new">Nothing here.</p>}
      </div>

      {data.pages > 1 ? (
        <div className="pager">
          <button type="button" className="seg" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)}>
            ← Previous
          </button>
          <span>
            Page {data.page} of {data.pages}
          </span>
          <button
            type="button"
            className="seg"
            disabled={data.page >= data.pages}
            onClick={() => setPage(data.page + 1)}
          >
            Next →
          </button>
        </div>
      ) : null}
    </section>
  );
}
