import { describe, expect, it } from "vitest";
import { readLines, type StreamEvent } from "../api";
import { readView, START, writeView } from "./location";
import { codePointLength, pieces, sliceByCodePoint } from "./spans";
import { headingPath, pageLabel } from "./words";

describe("spans", () => {
  it("counts like Python, not like JavaScript", () => {
    // In Python: s = "A 😀 day"; len(s) == 7; s[4:7] == "day"
    const text = "A 😀 day";
    expect(text.length).toBe(8);
    expect(codePointLength(text)).toBe(7);
    expect(sliceByCodePoint(text, 4, 7)).toBe("day");
    expect(sliceByCodePoint(text, 2, 3)).toBe("😀");
  });

  it("marks the right words after an emoji", () => {
    expect(pieces("😀😀 one two", [[7, 10]])).toEqual([
      { text: "😀😀 one ", marked: false },
      { text: "two", marked: true },
    ]);
  });

  it("joins marks that overlap and drops what is outside", () => {
    expect(pieces("abcdef", [[4, 99], [-3, 1], [0, 2], [2, 3], [5, 5], [50, 60]])).toEqual([
      { text: "abc", marked: true },
      { text: "d", marked: false },
      { text: "ef", marked: true },
    ]);
  });

  it("never loses text", () => {
    const text = "Größe – 27 days 😀 of leave";
    for (let start = -2; start < 30; start += 1)
      for (let end = start; end < 32; end += 3)
        expect(pieces(text, [[start, end]]).map((piece) => piece.text).join("")).toBe(text);
  });
});

describe("the address", () => {
  it("holds the whole view", () => {
    const view = {
      desk: "document" as const,
      collection: 3,
      inquiry: 8,
      record: 5,
      reader: { document: 5, page: 2, start: 0, end: 40 },
    };
    expect(writeView(view)).toBe("?desk=document&collection=3&inquiry=8&record=5&at=5.2.0.40");
    expect(readView(writeView(view))).toEqual(view);
  });

  it("is short at the start", () => {
    expect(writeView(START)).toBe("/");
    expect(readView("")).toEqual(START);
  });

  it.each([
    "?desk=nowhere&collection=-1&inquiry=x&at=abc",
    "?desk=document",
    "?at=0.1",
    "?collection=1e9&at=<script>",
  ])("ignores nonsense: %s", (address) => {
    expect(readView(address)).toEqual(START);
  });

  it("drops a mark that is not a stretch of text", () => {
    expect(readView("?at=5.2.40.40").reader).toEqual({ document: 5, page: 2, start: null, end: null });
    expect(readView("?at=5").reader).toEqual({ document: 5, page: 1, start: null, end: null });
  });
});

describe("the event stream", () => {
  it("survives network chunks that end anywhere, even inside a character", async () => {
    const events: StreamEvent[] = [
      { event: "stage", stage: "searching" },
      { event: "error", error: { code: "x", message: "Größe 😀" } },
    ];
    const bytes = new TextEncoder().encode(events.map((event) => `${JSON.stringify(event)}\n`).join(""));
    for (const size of [1, 2, 3, 7, 1000]) {
      const seen: StreamEvent[] = [];
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          for (let at = 0; at < bytes.length; at += size) controller.enqueue(bytes.slice(at, at + size));
          controller.close();
        },
      });
      await readLines(body, (event) => seen.push(event));
      expect(seen).toEqual(events);
    }
  });
});

describe("labels", () => {
  it("names pages and parts", () => {
    expect(pageLabel({ page_first: 3, page_last: 3, page_kind: "page" })).toBe("p. 3");
    expect(pageLabel({ page_first: 3, page_last: 4, page_kind: "page" })).toBe("pp. 3–4");
    expect(pageLabel({ page_first: 2, page_last: 2, page_kind: "part" })).toBe("part 2");
  });

  it("does not repeat the title in the path of headings", () => {
    expect(headingPath({ title: "Employee Handbook", heading: "Employee Handbook › Leave › Annual leave" })).toBe(
      "Leave › Annual leave",
    );
    expect(headingPath({ title: "Handbook", heading: "" })).toBe("");
  });
});
