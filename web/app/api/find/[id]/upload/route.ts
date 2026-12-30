import { readFile } from "node:fs/promises";
import path from "node:path";

import { NextRequest, NextResponse } from "next/server";

import { hasDatabase } from "@/lib/db";
import { runDir } from "@/lib/findFiles";
import { isItemNumber, isRunId } from "@/lib/findInput";
import { catalogueName, queueUploads, uploaderRunning, uploadStates } from "@/lib/uploads";

export const dynamic = "force-dynamic";

type Params = { params: Promise<{ id: string }> };

const bad = (error: string) => NextResponse.json({ error }, { status: 400 });

/** What this photo would be uploaded to (?item=), and how its upload is going. */
export async function GET(req: NextRequest, { params }: Params) {
  const { id } = await params;
  if (!isRunId(id)) return bad("bad run id");
  if (!hasDatabase()) return bad("Uploading needs the catalogue database, which is not set up.");
  const item = req.nextUrl.searchParams.get("item") ?? "";
  return NextResponse.json({
    name: isItemNumber(item) ? await catalogueName(item) : null,
    upload: (await uploadStates([id])).get(id) ?? null,
    uploader: await uploaderRunning(),
  });
}

/** Queue this photo for the OMS: { item: "90008" } */
export async function POST(req: NextRequest, { params }: Params) {
  const { id } = await params;
  if (!isRunId(id)) return bad("bad run id");
  if (!hasDatabase()) return bad("Uploading needs the catalogue database, which is not set up.");
  const { item } = (await req.json().catch(() => null)) ?? {};
  if (!isItemNumber(item)) return bad("Type the item number from the OMS.");
  const run = await readFile(path.join(runDir(id), "status.json"), "utf8")
    .then(JSON.parse)
    .catch(() => null);
  if (run?.status !== "done") return bad("There is no photo to upload.");
  const { name, pack, size } = run;
  if (!(await queueUploads([{ item, name, pack, size, run_id: id }])))
    return bad("Another photo for this item is being uploaded right now. Try again in a minute.");
  return NextResponse.json({ ok: true });
}
