/** What someone typed on the "Find an image" screen, checked and tidied. */
export type FindInput = { name: string; pack: string; size: string };

export function parseFindInput(body: unknown): FindInput | { error: string } {
  const b = (body ?? {}) as Record<string, unknown>;
  const text = (v: unknown) => (typeof v === "string" ? v.replace(/\s+/g, " ").trim() : "");
  const name = text(b.name);
  const pack = text(b.pack);
  const size = text(b.size);
  if (name.length < 3) return { error: "Type the product description." };
  if (name.length > 200 || size.length > 40) return { error: "That is too long." };
  if (pack && !/^[1-9]\d{0,3}$/.test(pack)) return { error: "Pack must be a whole number, like 12." };
  return { name, pack, size };
}

/** An OMS item number. The uploader names the file after it, so nothing else gets through. */
export const isItemNumber = (item: unknown): item is string =>
  typeof item === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(item);

/** Run ids are made by this app; anything else must not reach the file system. */
export const isRunId = (id: string) => /^find-[0-9a-f]{8}$/.test(id);
export const isListId = (id: string) => /^list-[0-9a-f]{8}$/.test(id);

const MAX_LIST_BYTES = 5 * 1024 * 1024;

/** The kind of list file this is, or why it cannot be used. */
export function checkListFile(name: string, size: number): { ext: "csv" | "xlsx" } | { error: string } {
  const ext = name.toLowerCase().split(".").pop();
  if (ext !== "csv" && ext !== "xlsx") return { error: "Choose an Excel (.xlsx) or .csv file." };
  if (size > MAX_LIST_BYTES) return { error: "That file is too big. Lists can be up to 5 MB." };
  return { ext };
}
