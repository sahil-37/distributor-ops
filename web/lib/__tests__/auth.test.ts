import { describe, expect, it } from "vitest";

import { hasBearerToken, timingSafeEqual } from "@/lib/auth";

describe("hasBearerToken", () => {
  it("accepts the configured token", () => {
    expect(hasBearerToken("Bearer s3cret", "s3cret")).toBe(true);
  });

  it("rejects a wrong or missing header", () => {
    expect(hasBearerToken("Bearer nope!", "s3cret")).toBe(false);
    expect(hasBearerToken("s3cret", "s3cret")).toBe(false);
    expect(hasBearerToken("Basic s3cret", "s3cret")).toBe(false);
    expect(hasBearerToken(null, "s3cret")).toBe(false);
  });

  it("fails closed when no token is configured", () => {
    expect(hasBearerToken("Bearer undefined", undefined)).toBe(false);
    expect(hasBearerToken("Bearer ", "")).toBe(false);
    expect(hasBearerToken("Bearer", "")).toBe(false);
  });
});

describe("timingSafeEqual", () => {
  it("compares strings", () => {
    expect(timingSafeEqual("abc", "abc")).toBe(true);
    expect(timingSafeEqual("abc", "abd")).toBe(false);
    expect(timingSafeEqual("abc", "abcd")).toBe(false);
  });
});
