import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

import { NextRequest, NextResponse } from "next/server";

import { LIST_SCRIPT, listDir, PYTHON, readLists, REPO_ROOT } from "@/lib/findFiles";
import { checkListFile } from "@/lib/findInput";
import { countQueues } from "@/lib/findQueue";

export const dynamic = "force-dynamic";

/** Every uploaded list, with how many products are in each queue. */
export async function GET() {
  const lists = await readLists();
  return NextResponse.json({
    lists: lists.map(({ id, file, created, items }) => ({
      id,
      file,
      created,
      total: items.length,
      counts: countQueues(items.map((i) => i.queue)),
    })),
  });
}

/** Read an uploaded product list. Nothing is searched until products are queued. */
export async function POST(req: NextRequest) {
  const file = (await req.formData().catch(() => null))?.get("file");
  if (!(file instanceof File)) return NextResponse.json({ error: "Choose a file." }, { status: 400 });
  const kind = checkListFile(file.name, file.size);
  if ("error" in kind) return NextResponse.json({ error: kind.error }, { status: 400 });

  const id = `list-${randomUUID().slice(0, 8)}`;
  const folder = listDir(id);
  await mkdir(folder, { recursive: true });
  let error = "The list could not be read.";
  try {
    await writeFile(path.join(folder, `upload.${kind.ext}`), Buffer.from(await file.arrayBuffer()));
    await promisify(execFile)(
      PYTHON,
      [LIST_SCRIPT, "parse", id, `--file-name=${file.name.slice(0, 120)}`],
      { cwd: REPO_ROOT, timeout: 60_000 },
    );
    const list = JSON.parse(await readFile(path.join(folder, "list.json"), "utf8"));
    if (!list.error) return NextResponse.json({ list_id: id });
    error = list.error;
  } catch {
    // answered below
  }
  await rm(folder, { recursive: true, force: true }); // only the copy just made
  return NextResponse.json({ error }, { status: 400 });
}
