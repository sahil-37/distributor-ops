import { describe, expect, it } from "vitest";

import { countQueues, type Entry, queueOf } from "../findQueue";

const entry = (over: Partial<Entry> = {}): Entry => ({
  row: 2, state: "finished", queued_at: 0, name: "COLA", pack: "", size: "", ...over,
});

describe("queueOf", () => {
  const good = { status: "done", check: false };
  const doubtful = { status: "done", check: true };
  it("follows a product from the file to a result", () => {
    expect(queueOf(undefined, null)).toBe("new");
    expect(queueOf(entry({ state: "queued" }), null)).toBe("working");
    expect(queueOf(entry({ state: "running" }), { status: "running" })).toBe("working");
    expect(queueOf(entry(), good)).toBe("good");
    expect(queueOf(entry(), doubtful)).toBe("check");
    for (const status of ["none", "error"]) expect(queueOf(entry(), { status })).toBe("none");
    expect(queueOf(entry(), null)).toBe("none");
  });
  it("lets a person's decision win", () => {
    expect(queueOf(entry({ decision: "use" }), doubtful)).toBe("good");
    expect(queueOf(entry({ decision: "reject" }), good)).toBe("none");
  });
  it("follows an upload, and puts a failed one back", () => {
    expect(queueOf(entry(), good, { state: "queued", error: "" })).toBe("uploading");
    expect(queueOf(entry(), good, { state: "done", error: "" })).toBe("uploaded");
    expect(queueOf(entry(), good, { state: "failed", error: "x" })).toBe("good");
  });
  it("counts every queue, empty ones too", () => {
    expect(countQueues(["new", "good", "good"])).toEqual({
      new: 1, working: 0, check: 0, none: 0, good: 2, uploading: 0, uploaded: 0,
    });
  });
});
