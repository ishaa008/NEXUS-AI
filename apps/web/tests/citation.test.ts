import { describe, expect, it } from "vitest";
import { citationLocation } from "../lib/api";

describe("citationLocation", () => {
  it("prefers the PDF page", () => {
    expect(citationLocation({ page: 2, chunk: 5 })).toBe("p. 2");
  });
  it("falls back to a 1-based chunk number when there are no pages", () => {
    expect(citationLocation({ page: null, chunk: 0 })).toBe("chunk 1");
  });
  it("is empty for citations saved before locations existed", () => {
    expect(citationLocation({})).toBe("");
  });
});
