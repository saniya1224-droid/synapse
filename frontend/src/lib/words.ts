import type { DocumentInfo, PageKind, Place } from "../api";

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count.toLocaleString("en")} ${count === 1 ? one : many}`;
}

export function pageLabel(place: Pick<Place, "page_first" | "page_last" | "page_kind">): string {
  const short = place.page_kind === "page" ? "p." : "part";
  if (place.page_first === place.page_last) return `${short} ${place.page_first}`;
  return `${place.page_kind === "page" ? "pp." : "parts"} ${place.page_first}–${place.page_last}`;
}

/** The headings above a passage, without the title of the document when it only repeats it. */
export function headingPath(place: Pick<Place, "heading" | "title">): string {
  const parts = place.heading.split(" › ").filter(Boolean);
  if (parts[0]?.toLowerCase() === place.title.toLowerCase()) parts.shift();
  return parts.join(" › ");
}

export function capital(kind: PageKind): string {
  return kind === "page" ? "Page" : "Part";
}

export function date(value: string): string {
  return new Date(value).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function fileSize(bytes: number): string {
  return bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} kB` : `${(bytes / 1_000_000).toFixed(1)} MB`;
}

export function isReady(document: DocumentInfo): boolean {
  return document.passages_ready === document.passages;
}
