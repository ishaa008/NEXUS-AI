import { describe, expect, it } from "vitest";
import { readSse, SseParser } from "@/lib/sse";

describe("SseParser", () => {
  it("parses events split across chunks", () => {
    const p = new SseParser();
    expect(p.push('event: delta\ndata: {"te')).toEqual([]);
    expect(p.push('xt":"Hi"}\n\nevent: done\ndata: {"message_id":"m1"}\n\n')).toEqual([
      { event: "delta", data: { text: "Hi" } },
      { event: "done", data: { message_id: "m1" } },
    ]);
  });

  it("handles CRLF, comments and non-JSON data", () => {
    const p = new SseParser();
    expect(p.push(": ping\r\n\r\ndata: plain text\r\n\r\n")).toEqual([
      { event: "message", data: "plain text" },
    ]);
  });
});

describe("readSse", () => {
  it("yields events from a byte stream, including a trailing unterminated event", async () => {
    const enc = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(enc.encode('event: citations\ndata: []\n\nevent: delta\ndata: {"text":"a"}'));
        c.close();
      },
    });
    const out = [];
    for await (const ev of readSse(body)) out.push(ev);
    expect(out).toEqual([
      { event: "citations", data: [] },
      { event: "delta", data: { text: "a" } },
    ]);
  });
});
