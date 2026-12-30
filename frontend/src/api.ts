/** The types follow `backend/app/schemas.py` and are written by hand. */

export type PageKind = "page" | "part";

export interface Health {
  embedding: { ready: boolean; model: string; message: string };
  llm: { configured: boolean; model: string; host: string; is_local: boolean };
  limits: { max_file_mb: number; max_pages: number };
}

export interface Collection {
  id: number;
  name: string;
  documents: number;
}

export interface DocumentInfo {
  id: number;
  collection_id: number;
  title: string;
  author: string;
  written_on: string | null;
  note: string;
  filename: string;
  kind: "pdf" | "txt";
  size: number;
  added_at: string;
  page_count: number;
  page_kind: PageKind;
  unreadable_pages: number[];
  passages: number;
  passages_ready: number;
}

export interface Section {
  title: string;
  level: number;
  page: number;
  start: number;
}

export interface DocumentDetail extends DocumentInfo {
  sections: Section[];
  summary: Result | null;
}

/** A stretch of a document. Offsets count Unicode code points, as Python does. */
export interface Place {
  document_id: number;
  title: string;
  heading: string;
  page_first: number;
  page_last: number;
  page_kind: PageKind;
  start: number;
  end: number;
}

export interface PageBlock {
  kind: "heading" | "paragraph" | "item" | "row";
  level: number;
  start: number;
  text: string;
  continued: boolean;
}

export interface PageText {
  document_id: number;
  number: number;
  start: number;
  end: number;
  blocks: PageBlock[];
}

export type Box = [left: number, top: number, right: number, bottom: number];
export type Mode = "keyword" | "semantic" | "hybrid";

export interface Rank {
  rank: number;
  score: number;
  points: number;
}

export interface Hit {
  rank: number;
  place: Place;
  text: string;
  matches: [number, number][];
  keyword: Rank | null;
  semantic: Rank | null;
  fused: number;
  why: string;
}

export interface Passage {
  place: Place;
  text: string;
}

export interface Note {
  number: number;
  place: Place;
  quote: string;
}

export interface Statement {
  text: string;
  notes: number[];
  caution: string;
}

export interface Removed {
  statement: string;
  quote: string;
  reason: string;
}

export interface Result {
  kind: "brief" | "extracts" | "declined";
  message: string;
  statements: Statement[];
  notes: Note[];
  removed: Removed[];
  passages: Passage[];
  searched_for: string;
  model: string;
  passages_total: number | null;
}

export interface Entry {
  id: number;
  inquiry_id: number;
  question: string;
  created_at: string;
  result: Result;
}

export interface InquiryInfo {
  id: number;
  title: string;
  collection_id: number | null;
  created_at: string;
  entries: number;
}

export interface Inquiry extends Omit<InquiryInfo, "entries"> {
  entries: Entry[];
}

export type ChangeKind = "same" | "changed" | "removed" | "added";

export interface Sentence {
  place: Place;
  text: string;
  marks: [number, number][];
}

export interface Change {
  kind: ChangeKind;
  left: Sentence | null;
  right: Sentence | null;
}

export interface SectionPair {
  left: string | null;
  right: string | null;
  similarity: number | null;
  changes: Change[];
}

export interface Comparison {
  left: DocumentInfo;
  right: DocumentInfo;
  sections: SectionPair[];
  counts: Record<ChangeKind, number>;
}

export type StreamEvent =
  | { event: "stage"; stage: "rewriting" | "searching" | "writing" | "checking" }
  | { event: "passages"; passages: Passage[] }
  | { event: "writing"; characters: number }
  | { event: "done"; entry?: Entry; summary?: Result }
  | { event: "error"; error: { code: string; message: string } };

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

async function open(path: string, options: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("unreachable", "The server cannot be reached. Check that the API is running.");
  }
  if (response.ok) return response;
  let body: { error?: { code: string; message: string } } = {};
  try {
    body = await response.json();
  } catch {
    // Not from our API, for example the development proxy when the API is down.
  }
  throw new ApiError(
    body.error?.code ?? "unreachable",
    body.error?.message ?? "The server cannot be reached. Check that the API is running.",
  );
}

async function call<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const options: RequestInit = { method, signal: signal ?? null };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  const response = await open(path, options);
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

/** Read a response made of one JSON object per line. A network chunk can end anywhere, even inside a character. */
export async function readLines(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: StreamEvent) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    rest += decoder.decode(value, { stream: !done });
    const lines = rest.split("\n");
    rest = lines.pop() ?? "";
    for (const line of lines) if (line) onEvent(JSON.parse(line) as StreamEvent);
    if (done) break;
  }
}

async function stream(
  path: string,
  body: unknown,
  signal: AbortSignal,
  onEvent: (event: StreamEvent) => void,
): Promise<Extract<StreamEvent, { event: "done" }>> {
  const response = await open(path, {
    method: "POST",
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
    signal,
  });
  let last: StreamEvent | null = null;
  if (response.body)
    await readLines(response.body, (event) => {
      last = event;
      onEvent(event);
    });
  // TypeScript does not see the assignment inside the callback.
  const final = last as StreamEvent | null;
  if (final?.event === "error") throw new ApiError(final.error.code, final.error.message);
  if (final?.event !== "done") throw new ApiError("interrupted", "The connection ended before the answer was complete.");
  return final;
}

export interface AskInput {
  question: string;
  collection_id: number | null;
  inquiry_id: number | null;
}

export const api = {
  health: () => call<Health>("/health"),
  collections: () => call<Collection[]>("/collections"),
  createCollection: (name: string) => call<Collection>("/collections", "POST", { name }),
  renameCollection: (id: number, name: string) => call<undefined>(`/collections/${id}`, "PATCH", { name }),
  deleteCollection: (id: number) => call<undefined>(`/collections/${id}`, "DELETE"),
  documents: () => call<DocumentInfo[]>("/documents"),
  document: (id: number, signal?: AbortSignal) => call<DocumentDetail>(`/documents/${id}`, "GET", undefined, signal),
  addDocument: (file: File, collectionId: number) => {
    const form = new FormData();
    form.append("file", file);
    form.append("collection_id", String(collectionId));
    return call<DocumentInfo>("/documents", "POST", form);
  },
  addSamples: () => call<DocumentInfo[]>("/samples", "POST"),
  changeDocument: (id: number, changes: Partial<DocumentInfo>) =>
    call<DocumentInfo>(`/documents/${id}`, "PATCH", changes),
  deleteDocument: (id: number) => call<undefined>(`/documents/${id}`, "DELETE"),
  page: (id: number, page: number, signal?: AbortSignal) =>
    call<PageText>(`/documents/${id}/pages/${page}`, "GET", undefined, signal),
  boxes: (id: number, page: number, start: number, end: number, signal?: AbortSignal) =>
    call<{ boxes: Box[] }>(`/documents/${id}/pages/${page}/boxes?start=${start}&end=${end}`, "GET", undefined, signal),
  imageUrl: (id: number, page: number) => `/api/documents/${id}/pages/${page}/image`,
  fileUrl: (id: number) => `/api/documents/${id}/file`,
  search: (query: string, mode: Mode, collectionId: number | null, signal?: AbortSignal) =>
    call<{ mode: Mode; hits: Hit[] }>("/search", "POST", { query, mode, collection_id: collectionId }, signal),
  ask: async (input: AskInput, signal: AbortSignal, onEvent: (event: StreamEvent) => void) => {
    const done = await stream("/ask", input, signal, onEvent);
    if (!done.entry) throw new ApiError("interrupted", "The server sent no answer.");
    return done.entry;
  },
  summarise: async (id: number, signal: AbortSignal, onEvent: (event: StreamEvent) => void) => {
    const done = await stream(`/documents/${id}/summary`, {}, signal, onEvent);
    if (!done.summary) throw new ApiError("interrupted", "The server sent no summary.");
    return done.summary;
  },
  compare: (left: number, right: number, signal?: AbortSignal) =>
    call<Comparison>("/compare", "POST", { left_id: left, right_id: right }, signal),
  inquiries: () => call<InquiryInfo[]>("/inquiries"),
  inquiry: (id: number, signal?: AbortSignal) => call<Inquiry>(`/inquiries/${id}`, "GET", undefined, signal),
  deleteInquiry: (id: number) => call<undefined>(`/inquiries/${id}`, "DELETE"),
};

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong in the interface. Reload the page.";
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}
