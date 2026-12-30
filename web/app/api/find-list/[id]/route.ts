import { NextRequest, NextResponse } from "next/server";

import { pausedWhy, readList, startWorker, writeEntry } from "@/lib/findFiles";
import { hasDatabase } from "@/lib/db";
import { isItemNumber } from "@/lib/findInput";
import { countQueues, PAGE_SIZE } from "@/lib/findQueue";
import { queueUploads, uploaderRunning } from "@/lib/uploads";

export const dynamic = "force-dynamic";

type Params = { params: Promise<{ id: string }> };

const notFound = () => NextResponse.json({ error: "This list was not found." }, { status: 404 });

/** One page of a list: ?queue=check&q=cola&page=2 */
export async function GET(req: NextRequest, { params }: Params) {
  const list = await readList((await params).id);
  if (!list) return notFound();
  const sp = req.nextUrl.searchParams;
  const queue = sp.get("queue") || "all";
  const q = (sp.get("q") ?? "").trim().toLowerCase();
  const items = list.items.filter(
    (i) =>
      (queue === "all" || i.queue === queue) &&
      (!q || i.name.toLowerCase().includes(q) || i.id.toLowerCase().includes(q)),
  );
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const page = Math.min(pages, Math.max(1, Number(sp.get("page")) || 1));
  const counts = countQueues(list.items.map((i) => i.queue));
  return NextResponse.json({
    file: list.file,
    skipped: list.skipped,
    total: list.items.length,
    counts,
    sendable: list.items.filter((i) => i.queue === "good" && isItemNumber(i.id)).length,
    uploader: counts.uploading ? await uploaderRunning() : true,
    paused: await pausedWhy(list),
    page,
    pages,
    items: items.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
  });
}

/**
 * { action: "find", rows: [2, 5] }     queue these products
 * { action: "find", next: true }       queue the next ones not started yet
 * { action: "find", rows: [2], name }  try one again, with a better description
 * { action: "use" | "reject", rows }   a person's decision on a found photo
 * { action: "upload" }                 send every good photo to the OMS
 * { action: "resume" }                 carry on after an interruption
 */
export async function POST(req: NextRequest, { params }: Params) {
  const { id } = await params;
  const list = await readList(id);
  if (!list) return notFound();
  const body = (await req.json().catch(() => null)) ?? {};
  const wanted = new Set<number>(Array.isArray(body.rows) ? body.rows : []);

  if (body.action === "resume") {
    startWorker();
  } else if (body.action === "use" || body.action === "reject") {
    for (const i of list.items)
      if (wanted.has(i.row) && ["good", "check"].includes(i.queue) && i.entry)
        await writeEntry(id, { ...i.entry, decision: body.action });
  } else if (body.action === "upload") {
    if (!hasDatabase())
      return NextResponse.json(
        { error: "Uploading needs the catalogue database, which is not set up." },
        { status: 400 },
      );
    await queueUploads(
      list.items.flatMap(({ queue, id: item, name, pack, size, entry }) =>
        queue === "good" && isItemNumber(item) && entry?.run_id
          ? [{ item, name, pack, size, run_id: entry.run_id }]
          : [],
      ),
    );
  } else if (body.action === "find") {
    const picked = list.items
      .filter((i) => (body.next ? i.queue === "new" : wanted.has(i.row) && !["working", "uploading"].includes(i.queue)))
      .slice(0, PAGE_SIZE);
    const better = typeof body.name === "string" ? body.name.replace(/\s+/g, " ").trim() : "";
    if (better && (better.length < 3 || better.length > 200 || picked.length !== 1))
      return NextResponse.json({ error: "Type the product description." }, { status: 400 });
    const queued_at = Date.now() / 1000;
    for (const { row, name, pack, size } of picked)
      await writeEntry(id, { row, state: "queued", queued_at, name: better || name, pack, size });
    if (picked.length) startWorker();
  } else {
    return NextResponse.json({ error: "Unknown action." }, { status: 400 });
  }
  return NextResponse.json({ ok: true });
}
