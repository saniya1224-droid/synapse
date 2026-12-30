/** What is on screen, kept in the address so that a view can be bookmarked and the Back button works. */

export type Desk = "ask" | "find" | "compare" | "document";

/** A page in the reader, with the passage to mark if there is one. */
export interface Position {
  document: number;
  page: number;
  start: number | null;
  end: number | null;
}

export interface View {
  desk: Desk;
  collection: number | null;
  inquiry: number | null;
  /** The document whose record is open on the desk. */
  record: number | null;
  reader: Position | null;
}

const DESKS: readonly Desk[] = ["ask", "find", "compare", "document"];

export const START: View = { desk: "ask", collection: null, inquiry: null, record: null, reader: null };

function positive(value: string | null | undefined): number | null {
  return value && /^\d{1,9}$/.test(value) && Number(value) > 0 ? Number(value) : null;
}

function offset(value: string | undefined): number | null {
  return value && /^\d{1,9}$/.test(value) ? Number(value) : null;
}

export function readView(search: string): View {
  const parameters = new URLSearchParams(search);
  const record = positive(parameters.get("record"));
  const desk = DESKS.find((name) => name === parameters.get("desk")) ?? "ask";
  const [document, page, start, end] = (parameters.get("at") ?? "").split(".");
  const documentId = positive(document);
  const from = offset(start);
  const to = offset(end);
  const marked = from !== null && to !== null && to > from;
  return {
    desk: desk === "document" && record === null ? "ask" : desk,
    collection: positive(parameters.get("collection")),
    inquiry: positive(parameters.get("inquiry")),
    record,
    reader:
      documentId === null
        ? null
        : { document: documentId, page: positive(page) ?? 1, start: marked ? from : null, end: marked ? to : null },
  };
}

export function writeView(view: View): string {
  const parameters = new URLSearchParams();
  if (view.desk !== "ask") parameters.set("desk", view.desk);
  if (view.collection !== null) parameters.set("collection", String(view.collection));
  if (view.inquiry !== null) parameters.set("inquiry", String(view.inquiry));
  if (view.record !== null && view.desk === "document") parameters.set("record", String(view.record));
  if (view.reader) {
    const { document, page, start, end } = view.reader;
    parameters.set("at", [document, page, ...(start === null || end === null ? [] : [start, end])].join("."));
  }
  const text = parameters.toString();
  return text ? `?${text}` : "/";
}
