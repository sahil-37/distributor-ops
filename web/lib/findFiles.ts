import { spawn } from "node:child_process";
import { closeSync, mkdirSync, openSync } from "node:fs";
import { readdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";

import type { Run } from "@/app/images/find/run";

import { isListId } from "./findInput";
import { type Entry, type ListRow, type Queue, queueOf, type Upload } from "./findQueue";
import { uploadStates } from "./uploads";

/** Files behind the "Find an image" screen (see scripts/images/find_*.py). */
export const REPO_ROOT = path.resolve(process.cwd(), "..");
export const PYTHON = path.join(REPO_ROOT, ".venv", "bin", "python");
export const LIST_SCRIPT = path.join(REPO_ROOT, "scripts", "images", "find_list.py");
const LISTS = path.join(REPO_ROOT, "work", "find_lists");
export const listDir = (id: string) => path.join(LISTS, id);
export const runDir = (id: string) => path.join(REPO_ROOT, "work", "find_runs", id);

export type Item = ListRow & { queue: Queue; entry?: Entry; run: Run | null; upload?: Upload };
export type List = {
  file: string;
  created: number;
  items: Item[];
  skipped: { row: number; text: string; why: string }[];
};

const readJson = async (file: string) => JSON.parse(await readFile(file, "utf8"));

/** A list with every product's state, or null if there is no such list. */
export async function readList(id: string): Promise<List | null> {
  if (!isListId(id)) return null;
  const dir = listDir(id);
  const list = await readJson(path.join(dir, "list.json")).catch(() => null);
  if (!list?.rows) return null;
  const files = (await readdir(dir)).filter((f) => /^row-\d+\.json$/.test(f));
  const entries = new Map<number, Entry>();
  const runs = new Map<number, Run | null>();
  await Promise.all(
    files.map(async (f) => {
      const entry: Entry = await readJson(path.join(dir, f));
      entries.set(entry.row, entry);
      if (entry.run_id)
        runs.set(
          entry.row,
          await readJson(path.join(runDir(entry.run_id), "status.json")).catch(() => null),
        );
    }),
  );
  const uploads = await uploadStates([...entries.values()].flatMap((e) => e.run_id ?? []));
  const items = (list.rows as ListRow[]).map((r) => {
    const entry = entries.get(r.row);
    const run = runs.get(r.row) ?? null;
    const upload = uploads.get(entry?.run_id ?? "");
    const queue = queueOf(entry, run, upload);
    return { ...r, name: entry?.name ?? r.name, entry, run, upload, queue };
  });
  return { file: list.file, created: list.created, skipped: list.skipped, items };
}

/** Every list that could be read, newest first. */
export async function readLists(): Promise<(List & { id: string })[]> {
  const ids = (await readdir(LISTS).catch(() => [])).filter(isListId);
  const lists = await Promise.all(
    ids.map(async (id) => {
      const list = await readList(id);
      return list ? [{ ...list, id }] : [];
    }),
  );
  return lists.flat().sort((a, b) => b.created - a.created);
}

export async function writeEntry(listId: string, entry: Entry): Promise<void> {
  const file = path.join(listDir(listId), `row-${entry.row}.json`);
  await writeFile(`${file}.app`, JSON.stringify(entry));
  await rename(`${file}.app`, file);
}

/** Start a worker. If one is already going, this one waits, then finds nothing left. */
export function startWorker(): void {
  mkdirSync(LISTS, { recursive: true });
  const log = openSync(path.join(LISTS, "worker.log"), "a");
  const child = spawn(PYTHON, [LIST_SCRIPT, "work"], {
    cwd: REPO_ROOT,
    detached: true,
    stdio: ["ignore", log, log],
  });
  child.on("error", () => {});
  child.unref();
  closeSync(log);
}

const START_GRACE_S = 15;

/** Why work is waiting with nothing doing it, or "" when all is well. */
export async function pausedWhy(list: List): Promise<string> {
  const waiting = list.items.filter((i) => i.queue === "working");
  if (!waiting.length) return "";
  const worker = await readJson(path.join(LISTS, "worker.json")).catch(() => ({}));
  if (worker.why) return worker.why;
  const now = Date.now() / 1000;
  if (!waiting.some((i) => now - i.entry!.queued_at > START_GRACE_S)) return "";
  try {
    process.kill(worker.pid, 0);
    return "";
  } catch {
    return "The computer may have restarted. Nothing is lost.";
  }
}
