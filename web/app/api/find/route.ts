import { randomUUID } from "node:crypto";
import { spawn } from "node:child_process";
import { closeSync, mkdirSync, openSync } from "node:fs";
import path from "node:path";

import { NextRequest, NextResponse } from "next/server";

import { parseFindInput } from "@/lib/findInput";

export const dynamic = "force-dynamic";

const REPO_ROOT = path.resolve(process.cwd(), "..");

/** Start a search for one typed product description; poll /api/find/<run_id>.
 * Runs on this machine, like /api/source/run, and for the same reasons. */
export async function POST(req: NextRequest) {
  const input = parseFindInput(await req.json().catch(() => null));
  if ("error" in input) return NextResponse.json({ error: input.error }, { status: 400 });

  const runId = `find-${randomUUID().slice(0, 8)}`;
  const folder = path.join(REPO_ROOT, "work", "find_runs", runId);
  mkdirSync(folder, { recursive: true });
  const log = openSync(path.join(folder, "run.log"), "a");
  // "--name=…" as one argument: a description starting with "-" stays a value.
  const child = spawn(
    path.join(REPO_ROOT, ".venv", "bin", "python"),
    [
      path.join(REPO_ROOT, "scripts", "images", "find_image.py"),
      runId,
      `--name=${input.name}`,
      `--pack=${input.pack}`,
      `--size=${input.size}`,
    ],
    { cwd: REPO_ROOT, detached: true, stdio: ["ignore", log, log] },
  );
  child.on("error", () => {});
  child.unref();
  closeSync(log);
  return NextResponse.json({ run_id: runId });
}
