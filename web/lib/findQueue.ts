/** Which queue each product of an uploaded list is in. Pure, so it can be tested. */

/** One product as read from the file. */
export type ListRow = { row: number; id: string; name: string; pack: string; size: string };

/** Its place in the queue (row-<n>.json), once it has been queued. */
export type Entry = {
  row: number;
  state: "queued" | "running" | "finished";
  queued_at: number;
  name: string;
  pack: string;
  size: string;
  run_id?: string;
  decision?: "use" | "reject";
};

/** How sending its photo to the OMS is going. */
export type Upload = { state: "queued" | "done" | "failed"; error: string };

export const QUEUES = ["new", "working", "check", "none", "good", "uploading", "uploaded"] as const;
export type Queue = (typeof QUEUES)[number];
export type Counts = Record<Queue, number>;

export const PAGE_SIZE = 50;

export function queueOf(
  entry: Entry | undefined,
  run: { status?: string; check?: boolean } | null,
  upload?: Upload,
): Queue {
  if (!entry) return "new";
  if (entry.state !== "finished") return "working";
  if (run?.status !== "done" || entry.decision === "reject") return "none";
  if (upload?.state === "queued") return "uploading";
  if (upload?.state === "done") return "uploaded";
  // A failed upload goes back to "good", so it can be sent again.
  return run.check && entry.decision !== "use" ? "check" : "good";
}

export function countQueues(queues: Queue[]): Counts {
  const counts: Counts = {
    new: 0, working: 0, check: 0, none: 0, good: 0, uploading: 0, uploaded: 0,
  };
  for (const q of queues) counts[q] += 1;
  return counts;
}
