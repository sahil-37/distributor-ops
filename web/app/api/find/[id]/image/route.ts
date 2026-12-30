import { readFile } from "node:fs/promises";
import path from "node:path";

import { NextRequest, NextResponse } from "next/server";

import { isRunId } from "@/lib/findInput";

export const dynamic = "force-dynamic";

/** The watermarked image for a finished run. */
export async function GET(_req: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isRunId(id)) return NextResponse.json({ error: "bad run id" }, { status: 400 });
  try {
    const file = path.resolve(process.cwd(), "..", "work", "find_runs", id, "image.jpg");
    return new NextResponse(new Uint8Array(await readFile(file)), {
      headers: { "Content-Type": "image/jpeg", "Cache-Control": "private, max-age=3600" },
    });
  } catch {
    return NextResponse.json({ error: "no image" }, { status: 404 });
  }
}
