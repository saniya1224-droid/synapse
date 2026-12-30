import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DocumentInfo, Health, Place, Result, StreamEvent } from "../api";
import { AskDesk } from "./AskDesk";
import { Brief } from "./Brief";
import { Library } from "./Library";
import { Reader } from "./Reader";

const HEALTH: Health = {
  embedding: { ready: true, model: "bge", message: "" },
  llm: { configured: true, model: "qwen", host: "127.0.0.1", is_local: true },
  limits: { max_file_mb: 1, max_pages: 400 },
};
const PLACE: Place = {
  document_id: 7,
  title: "Handbook",
  heading: "Handbook › Leave",
  page_first: 1,
  page_last: 1,
  page_kind: "page",
  start: 10,
  end: 17,
};
const RESULT: Result = {
  kind: "brief",
  message: "",
  statements: [{ text: "You have 27 days.", notes: [1], caution: "" }],
  notes: [{ number: 1, place: PLACE, quote: "27 days of leave" }],
  removed: [],
  passages: [{ place: PLACE, text: "27 days of leave" }],
  searched_for: "",
  model: "qwen",
  passages_total: null,
};
const DOCUMENT: DocumentInfo = {
  id: 7,
  collection_id: 1,
  title: "Handbook",
  author: "",
  written_on: null,
  note: "",
  filename: "handbook.pdf",
  kind: "pdf",
  size: 1000,
  added_at: "2026-01-01T00:00:00Z",
  page_count: 2,
  page_kind: "page",
  unreadable_pages: [],
  passages: 4,
  passages_ready: 4,
};
const NONE: ReadonlySet<number> = new Set();

type Handler = (url: string, options: RequestInit) => Response | Promise<Response>;
let handler: Handler;

beforeEach(() => {
  vi.stubGlobal("fetch", (url: string, options: RequestInit = {}) => Promise.resolve(handler(url, options)));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Brief", () => {
  it("opens the cited passage from the number and from the note", async () => {
    const onOpen = vi.fn();
    render(<Brief result={RESULT} gone={NONE} onOpen={onOpen} />);
    await userEvent.click(screen.getByRole("button", { name: "Note 1: open Handbook" }));
    await userEvent.click(screen.getByText("27 days of leave"));
    expect(onOpen.mock.calls).toEqual([[PLACE], [PLACE]]);
  });

  it("shows markup from a model or a document as plain text", () => {
    const attack = '<img src=x onerror="alert(1)"> [portal](http://evil.example)';
    const { container } = render(
      <Brief
        result={{ ...RESULT, statements: [{ text: attack, notes: [1], caution: "" }], notes: [{ number: 1, place: PLACE, quote: attack }] }}
        gone={NONE}
        onOpen={vi.fn()}
      />,
    );
    expect(container.querySelector("img, a")).toBeNull();
    expect(screen.getAllByText(attack, { exact: false })).toHaveLength(2);
  });

  it("tells the reader what was removed, and does not call extracts an answer", () => {
    const removed = [{ statement: "You have 40 days.", quote: "40 days", reason: "The quoted words are not in passage 1." }];
    const { rerender } = render(<Brief result={{ ...RESULT, removed }} gone={NONE} onOpen={vi.fn()} />);
    expect(screen.getByText("1 citation from the language model did not pass the check")).toBeTruthy();
    rerender(
      <Brief
        result={{ ...RESULT, kind: "extracts", message: "These are sentences, not a written answer.", statements: [] }}
        gone={NONE}
        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByText("These are sentences, not a written answer.")).toBeTruthy();
    expect(screen.queryByText(/Written by/)).toBeNull();
  });

  it("keeps the quotation of a deleted document, but not its link", () => {
    render(<Brief result={RESULT} gone={new Set([7])} onOpen={vi.fn()} />);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Note 1: open Handbook" }).disabled).toBe(true);
    expect(screen.getByText("This document has been deleted.")).toBeTruthy();
  });
});

describe("AskDesk", () => {
  const props = {
    hidden: false,
    health: HEALTH,
    collection: null,
    collectionName: "all documents",
    inquiryId: null,
    documents: new Set([7]),
    onInquiry: vi.fn(),
    onOpen: vi.fn(),
  };

  function streaming(events: StreamEvent[], signal: AbortSignal | null | undefined, keepOpen: boolean): Response {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        const encoder = new TextEncoder();
        for (const event of events) controller.enqueue(encoder.encode(`${JSON.stringify(event)}\n`));
        if (!keepOpen) controller.close();
        signal?.addEventListener("abort", () => controller.error(new DOMException("Stopped", "AbortError")));
      },
    });
    return new Response(body);
  }

  it("shows progress, and Stop ends the request without an error message", async () => {
    let signal: AbortSignal | null | undefined;
    handler = (url, options) => {
      if (url !== "/api/ask") return Response.json([]);
      signal = options.signal;
      return streaming([{ event: "stage", stage: "writing" }, { event: "writing", characters: 120 }], signal, true);
    };
    render(<AskDesk {...props} />);
    await userEvent.type(screen.getByLabelText("Question"), "How many days?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByText("Writing, 120 characters so far…");
    const stop = screen.getByRole("button", { name: "Stop" });
    await userEvent.click(stop);
    // Another element, not the same one with a new type. In a real browser the click would otherwise submit the form
    // again; jsdom does not show that, scripts/walkthrough.mjs does.
    expect(await screen.findByRole("button", { name: "Ask" })).not.toBe(stop);
    expect(signal?.aborted).toBe(true);
    expect(screen.queryByRole("alert")).toBeNull();
    // The question is still there to be changed and asked again.
    expect(screen.getByLabelText<HTMLTextAreaElement>("Question").value).toBe("How many days?");
  });

  it("opens the new inquiry and its first source when the answer is complete", async () => {
    const entry = { id: 1, inquiry_id: 5, question: "How many days?", created_at: "2026-01-01T00:00:00Z", result: RESULT };
    handler = (url, options) =>
      url === "/api/ask" ? streaming([{ event: "done", entry }], options.signal, false) : Response.json([]);
    const onInquiry = vi.fn();
    render(<AskDesk {...props} onInquiry={onInquiry} />);
    await userEvent.type(screen.getByLabelText("Question"), "How many days?{Enter}");
    await waitFor(() => expect(onInquiry).toHaveBeenCalledWith(5, PLACE));
  });

  it("takes away the mark of an earlier question when there is no source", async () => {
    const declined: Result = { ...RESULT, kind: "declined", message: "Not in the documents.", statements: [], notes: [] };
    const entry = { id: 1, inquiry_id: 6, question: "Who won?", created_at: "2026-01-01T00:00:00Z", result: declined };
    handler = (url, options) =>
      url === "/api/ask" ? streaming([{ event: "done", entry }], options.signal, false) : Response.json([]);
    const onInquiry = vi.fn();
    render(<AskDesk {...props} onInquiry={onInquiry} />);
    await userEvent.type(screen.getByLabelText("Question"), "Who won?{Enter}");
    await waitFor(() => expect(onInquiry).toHaveBeenCalledWith(6, null));
  });

  it("reports a stream that breaks off", async () => {
    handler = (url, options) =>
      url === "/api/ask" ? streaming([{ event: "stage", stage: "writing" }], options.signal, false) : Response.json([]);
    render(<AskDesk {...props} />);
    await userEvent.type(screen.getByLabelText("Question"), "How many days?{Enter}");
    expect((await screen.findByRole("alert")).textContent).toContain("ended before the answer was complete");
  });

  it("warns before document text leaves the computer", () => {
    handler = () => Response.json([]);
    const remote = { ...HEALTH, llm: { ...HEALTH.llm, host: "api.example.com", is_local: false } };
    const { rerender } = render(<AskDesk {...props} />);
    expect(screen.queryByText(/Leaves this computer/)).toBeNull();
    rerender(<AskDesk {...props} health={remote} />);
    expect(screen.getByText(/sends passages from your documents to api.example.com/)).toBeTruthy();
  });
});

describe("Library", () => {
  it("lists every refused file with its reason and adds the others", async () => {
    const sent: string[] = [];
    handler = (_, options) => {
      const file = (options.body as FormData).get("file") as File;
      sent.push(file.name);
      return file.name === "scan.pdf"
        ? Response.json({ error: { code: "scanned_pdf", message: "No text was found.", details: null } }, { status: 422 })
        : Response.json(DOCUMENT, { status: 201 });
    };
    const onChanged = vi.fn(() => Promise.resolve());
    const { container } = render(
      <Library
        health={HEALTH}
        collections={[{ id: 1, name: "Policies", documents: 0 }]}
        documents={[]}
        collection={1}
        opened={null}
        onCollection={vi.fn()}
        onDocument={vi.fn()}
        onChanged={onChanged}
      />,
    );
    const picker = container.querySelector<HTMLInputElement>("input[type=file]");
    if (!picker) throw new Error("No file input");
    const large = new File([new Uint8Array(1024 * 1024 + 1)], "large.txt");
    await userEvent.upload(picker, [new File(["a"], "scan.pdf"), new File(["b"], "good.txt"), large]);
    const notice = await screen.findByRole("alert");
    expect(notice.textContent).toContain("scan.pdf was not added. No text was found.");
    expect(notice.textContent).toContain("large.txt was not added. It is over the limit of 1 MB.");
    expect(sent).toEqual(["scan.pdf", "good.txt"]);
    expect(onChanged).toHaveBeenCalledOnce();
  });
});

describe("Reader", () => {
  it("marks exactly the cited words", async () => {
    handler = (url) =>
      url.includes("/pages/")
        ? Response.json({
            document_id: 7,
            number: 1,
            start: 0,
            end: 40,
            blocks: [
              { kind: "heading", level: 1, start: 0, text: "Leave 😀", continued: false },
              { kind: "paragraph", level: 0, start: 9, text: "😀 27 days of leave.", continued: false },
            ],
          })
        : Response.json({ ...DOCUMENT, sections: [], summary: null });
    const { container } = render(
      <Reader position={{ document: 7, page: 1, start: 11, end: 18 }} version={0} onMove={vi.fn()} onOpenRecord={vi.fn()} />,
    );
    await screen.findByText("Page 1 of 2");
    await waitFor(() => expect(container.querySelector("mark")?.textContent).toBe("27 days"));
    expect(container.querySelectorAll("mark")).toHaveLength(1);
  });
});
