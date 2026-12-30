import { readFile } from "node:fs/promises";
import path from "node:path";

import { NextRequest, NextResponse } from "next/server";

import { isRunId } from "@/lib/findInput";

export const dynamic = "force-dynamic";

export async function GET(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isRunId(id)) return NextResponse.json({ error: "bad run id" }, { status: 400 });
  try {
    const file = path.resolve(process.cwd(), "..", "work", "find_runs", id, "status.json");
    return NextResponse.json(JSON.parse(await readFile(file, "utf8")));
  } catch {
    // The script has not written anything yet.
    return NextResponse.json({ status: "running", step: "search", found: null, matched: null });
  }
}
