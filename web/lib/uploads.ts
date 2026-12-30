import { copyFile, mkdir, readFile } from "node:fs/promises";
import path from "node:path";

import { desc, eq, inArray, sql } from "drizzle-orm";
import { cookies } from "next/headers";

import type { Run } from "@/app/images/find/run";

import { db, hasDatabase } from "./db";
import { runDir } from "./findFiles";
import type { Upload } from "./findQueue";
import { products, reviews, uploadJobs } from "./schema";

/**
 * Sending found photos to the OMS. Nothing here talks to the OMS: a job goes
 * in the same queue the catalogue screens use, and scripts/images/worker.py
 * uploads it and reports back.
 */

/** The photo's address in the app. One per search, so a job always names the
 * exact photo a person saw, even if the product is searched again. */
const photoUrl = (runId: string) => `/images/find/${runId}.jpg`;

/** Upload state per run id; a photo nobody has sent has none. */
export async function uploadStates(runIds: string[]): Promise<Map<string, Upload>> {
  const states = new Map<string, Upload>();
  if (!runIds.length || !hasDatabase()) return states;
  const rows = await db
    .select({ url: uploadJobs.imageUrl, state: uploadJobs.state, error: uploadJobs.error })
    .from(uploadJobs)
    .where(inArray(uploadJobs.imageUrl, runIds.map(photoUrl)))
    .orderBy(desc(uploadJobs.id));
  const latest = new Map<string, Upload>();
  for (const r of rows)
    if (!latest.has(r.url))
      latest.set(r.url, {
        state: r.state === "done" || r.state === "failed" ? r.state : "queued",
        // The worker's marker for a session that needs signing in to again.
        error: r.error?.startsWith("auth_expired")
          ? "the OMS sign-in has expired. Sign in again, then resend"
          : (r.error ?? ""),
      });
  for (const id of runIds) {
    const found = latest.get(photoUrl(id));
    if (found) states.set(id, found);
  }
  return states;
}

export type ToUpload = { item: string; name: string; pack: string; size: string; run_id: string };

/** Queue these photos for the OMS. Returns how many were queued. */
export async function queueUploads(wanted: ToUpload[]): Promise<number> {
  const who = (await cookies()).get("who")?.value || "stakeholder";
  const folder = path.resolve(process.cwd(), "public", "images", "find");
  await mkdir(folder, { recursive: true });
  let queued = 0;
  for (const w of wanted) {
    const run: Run = JSON.parse(await readFile(path.join(runDir(w.run_id), "status.json"), "utf8"));
    if (run.status !== "done") continue;
    // image.jpg is the one with the logo; the plain photo is never sent.
    await copyFile(path.join(runDir(w.run_id), "image.jpg"), path.join(folder, `${w.run_id}.jpg`));
    const url = photoUrl(w.run_id);
    const photo = {
      status: "accepted",
      severity: run.flags?.length ? "flagged" : "clean",
      flags: (run.flags ?? []).map((f) => ({ code: f.label, ...f })),
      detSize: run.seen?.size ?? null,
      detPack: run.seen?.pack ?? null,
      detFlavour: run.seen?.variant ?? null,
      imageUrl: url,
      enhancedUrl: url,
      thumbUrl: url,
      updatedAt: new Date(),
    };
    await db
      .insert(products)
      .values({
        id: w.item,
        name: w.name,
        batch: "find an image",
        catSize: w.size || null,
        catPack: w.pack ? Number(w.pack) : null,
        ...photo,
      })
      // Already in the catalogue: its name and category stay, the photo changes.
      .onConflictDoUpdate({ target: products.id, set: photo });
    const decision = { decision: "approved", reviewer: who, decidedAt: new Date() };
    await db
      .insert(reviews)
      .values({ productId: w.item, ...decision })
      .onConflictDoUpdate({ target: reviews.productId, set: decision });
    // One live job per product. One still waiting takes the newer photo; one
    // already being uploaded is left to finish.
    const job = await db
      .insert(uploadJobs)
      .values({ productId: w.item, imageUrl: url, origin: "pipeline", state: "queued" })
      .onConflictDoUpdate({
        target: uploadJobs.productId,
        targetWhere: sql`state in ('queued','claimed','uploading')`,
        set: { imageUrl: url, updatedAt: new Date() },
        setWhere: sql`${uploadJobs.state} = 'queued'`,
      })
      .returning({ id: uploadJobs.id });
    queued += job.length;
  }
  return queued;
}

/** The catalogue's own name for an item number, or null if it is not there. */
export async function catalogueName(item: string): Promise<string | null> {
  const [p] = await db.select({ name: products.name }).from(products).where(eq(products.id, item));
  return p?.name ?? null;
}

const UPLOADER_QUIET_S = 180;

/** Is the machine that uploads to the OMS checking in? */
export async function uploaderRunning(): Promise<boolean> {
  const res = await db.execute<{ age: number | null }>(
    sql`select extract(epoch from now() - max(last_seen))::int as age from workers`,
  );
  const age = res.rows[0]?.age ?? null;
  return age !== null && age < UPLOADER_QUIET_S;
}
