import { describe, expect, it } from "vitest";

import { checkListFile, isItemNumber, isListId, isRunId, parseFindInput } from "../findInput";

describe("parseFindInput", () => {
  it("tidies spacing and keeps optional fields blank", () => {
    expect(parseFindInput({ name: "  COLA   12OZ CAN " })).toEqual({
      name: "COLA 12OZ CAN",
      pack: "",
      size: "",
    });
  });
  it("needs a description", () => {
    expect(parseFindInput({ name: " " })).toHaveProperty("error");
    expect(parseFindInput(null)).toHaveProperty("error");
  });
  it("only takes a whole number for the pack", () => {
    expect(parseFindInput({ name: "COLA", pack: "12" })).toMatchObject({ pack: "12" });
    for (const pack of ["0", "-1", "1.5", "a dozen"])
      expect(parseFindInput({ name: "COLA", pack })).toHaveProperty("error");
  });
});

describe("isItemNumber", () => {
  it("takes OMS numbers and nothing that could be a path", () => {
    for (const ok of ["90008", "ES-600"]) expect(isItemNumber(ok)).toBe(true);
    for (const no of ["", "../1", "1/2", "1.jpg", " 1", 7, null]) expect(isItemNumber(no)).toBe(false);
  });
});

describe("isRunId", () => {
  it("refuses anything that could be a path", () => {
    expect(isRunId("find-0a1b2c3d")).toBe(true);
    for (const id of ["../secrets", "find-", "find-0a1b2c3d/..", "src-0a1b2c3d"])
      expect(isRunId(id)).toBe(false);
  });
});

describe("product list uploads", () => {
  it("takes Excel and CSV only, up to 5 MB", () => {
    expect(checkListFile("Order.XLSX", 100)).toEqual({ ext: "xlsx" });
    expect(checkListFile("order.csv", 100)).toEqual({ ext: "csv" });
    for (const name of ["order.pdf", "order.xls", "order"])
      expect(checkListFile(name, 100)).toHaveProperty("error");
    expect(checkListFile("order.csv", 6 * 1024 * 1024)).toHaveProperty("error");
  });
  it("refuses list ids that could be a path", () => {
    expect(isListId("list-0a1b2c3d")).toBe(true);
    for (const id of ["../list-0a1b2c3d", "list-", "find-0a1b2c3d"]) expect(isListId(id)).toBe(false);
  });
});
