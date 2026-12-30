import { useEffect, useRef, useState } from "react";
import { api, type Box, type DocumentDetail, isAbort, messageOf, type PageBlock, type PageText } from "../api";
import type { Position } from "../lib/location";
import { codePointLength, pieces } from "../lib/spans";
import { capital, plural } from "../lib/words";
import { Notice } from "./Common";

interface Props {
  position: Position | null;
  /** Changes when a document was edited, so that its title is loaded again. */
  version: number;
  onMove: (position: Position) => void;
  onOpenRecord: (id: number) => void;
}

export function Reader({ position, version, onMove, onOpenRecord }: Props) {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [problem, setProblem] = useState("");
  const [facsimile, setFacsimile] = useState(false);
  const id = position?.document ?? null;

  useEffect(() => {
    if (id === null) return;
    const abort = new AbortController();
    api
      .document(id, abort.signal)
      .then((loaded) => {
        setDetail(loaded);
        setProblem("");
      })
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setDetail(null);
        setProblem(messageOf(error));
      });
    return () => abort.abort();
  }, [id, version]);

  if (!position)
    return (
      <section className="reader empty" aria-label="Source page">
        <p>The source page opens here, at the passage you choose.</p>
      </section>
    );
  if (problem)
    return (
      <section className="reader" aria-label="Source page">
        <Notice title="This page cannot be shown.">{problem}</Notice>
      </section>
    );
  if (!detail || detail.id !== id)
    return (
      <section className="reader empty" aria-label="Source page" aria-busy="true">
        <p>Opening the document…</p>
      </section>
    );

  const page = Math.min(position.page, detail.page_count);
  const turn = (to: number) => onMove({ document: detail.id, page: to, start: position.start, end: position.end });
  const label = capital(detail.page_kind);
  const picture = facsimile && detail.kind === "pdf";
  return (
    <section className="reader" aria-label="Source page">
      <header>
        <h2>
          <button type="button" className="plain title" onClick={() => onOpenRecord(detail.id)}>
            {detail.title}
          </button>
        </h2>
        <div className="controls">
          <button type="button" onClick={() => turn(page - 1)} disabled={page <= 1} aria-label={`Previous ${label.toLowerCase()}`}>
            ←
          </button>
          <span aria-live="polite">
            {label} {page} of {detail.page_count}
          </span>
          <button
            type="button"
            onClick={() => turn(page + 1)}
            disabled={page >= detail.page_count}
            aria-label={`Next ${label.toLowerCase()}`}
          >
            →
          </button>
          {detail.sections.length > 0 && (
            <select
              aria-label="Go to a section"
              value=""
              onChange={(event) => {
                const section = detail.sections[Number(event.target.value)];
                if (section)
                  onMove({
                    document: detail.id,
                    page: section.page,
                    start: section.start,
                    end: section.start + codePointLength(section.title),
                  });
              }}
            >
              <option value="" disabled>
                Contents
              </option>
              {detail.sections.map((section, index) => (
                <option key={section.start} value={index}>
                  {"\u2003".repeat(Math.min(section.level - 1, 3)) + section.title}
                </option>
              ))}
            </select>
          )}
          {detail.kind === "pdf" && (
            <span className="toggle" role="group" aria-label="How the page is shown">
              <button type="button" aria-pressed={!facsimile} onClick={() => setFacsimile(false)}>
                Text
              </button>
              <button type="button" aria-pressed={facsimile} onClick={() => setFacsimile(true)}>
                Original
              </button>
            </span>
          )}
        </div>
      </header>
      {picture ? (
        <PagePicture key={`${detail.id}.${page}`} position={{ ...position, page }} title={detail.title} />
      ) : (
        <PageSheet
          position={{ ...position, page }}
          unreadable={detail.unreadable_pages.includes(page)}
          onContinue={() => turn(page + 1)}
        />
      )}
      {detail.page_kind === "part" && (
        <p className="aside">
          A text file has no pages. This one is divided into {plural(detail.page_count, "part")} so that a place in it can
          be named.
        </p>
      )}
    </section>
  );
}

function PageSheet({ position, unreadable, onContinue }: { position: Position; unreadable: boolean; onContinue: () => void }) {
  const [page, setPage] = useState<PageText | null>(null);
  const [problem, setProblem] = useState("");
  const sheet = useRef<HTMLDivElement>(null);
  const { document, page: number, start, end } = position;

  useEffect(() => {
    const abort = new AbortController();
    api
      .page(document, number, abort.signal)
      .then((loaded) => {
        setPage(loaded);
        setProblem("");
      })
      .catch((error: unknown) => {
        if (!isAbort(error)) setProblem(messageOf(error));
      });
    return () => abort.abort();
  }, [document, number]);

  const loaded = page !== null && page.document_id === document && page.number === number;
  useEffect(() => {
    if (loaded) reveal(sheet.current);
  }, [loaded, document, number, start, end]);

  if (problem) return <Notice title="This page cannot be shown.">{problem}</Notice>;
  if (!page || !loaded)
    return (
      <div className="sheet" aria-busy="true">
        <p className="quiet">Loading the page…</p>
      </div>
    );
  return (
    // Focusable, so that the page can be scrolled with the keyboard.
    <div className="sheet" ref={sheet} tabIndex={0} role="region" aria-label="Text of the page">
      {page.blocks.length === 0 && (
        <p className="quiet">
          {unreadable ? "No text could be read on this page. It may be a picture." : "There is no text on this page."}
        </p>
      )}
      {page.blocks.map((block) => (
        <Block key={block.start} block={block} start={start} end={end} />
      ))}
      {start !== null && end !== null && start < page.end && end > page.end && (
        <button type="button" className="link" onClick={onContinue}>
          The passage continues on the next page
        </button>
      )}
    </div>
  );
}

function Block({ block, start, end }: { block: PageBlock; start: number | null; end: number | null }) {
  const marks: [number, number][] = start === null || end === null ? [] : [[start - block.start, end - block.start]];
  const content = pieces(block.text, marks).map((piece, index) =>
    piece.marked ? <mark key={index}>{piece.text}</mark> : piece.text,
  );
  if (block.kind === "heading") {
    if (block.level <= 1) return <h3>{content}</h3>;
    return block.level === 2 ? <h4>{content}</h4> : <h5>{content}</h5>;
  }
  return <p className={block.continued ? `${block.kind} continued` : block.kind}>{content}</p>;
}

function PagePicture({ position, title }: { position: Position; title: string }) {
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");
  const sheet = useRef<HTMLDivElement>(null);
  const { document, page, start, end } = position;

  useEffect(() => {
    if (start === null || end === null) return;
    const abort = new AbortController();
    api
      .boxes(document, page, start, end, abort.signal)
      .then((found) => setBoxes(found.boxes))
      .catch((error: unknown) => {
        if (!isAbort(error)) setBoxes([]);
      });
    return () => abort.abort();
  }, [document, page, start, end]);

  const marks = start === null ? [] : boxes;
  useEffect(() => {
    if (state === "shown") reveal(sheet.current);
  }, [state, boxes]);

  return (
    <div className="sheet picture" ref={sheet} tabIndex={0} role="region" aria-label="Picture of the page" aria-busy={state === "loading"}>
      {state === "loading" && <p className="quiet">Drawing the page…</p>}
      {state === "failed" && <Notice title="The picture of this page could not be loaded.">Its text is still available.</Notice>}
      <div className="facsimile" hidden={state === "failed"}>
        <img
          src={api.imageUrl(document, page)}
          alt={`Page ${page} of ${title}. Choose Text to read it.`}
          onLoad={() => setState("shown")}
          onError={() => setState("failed")}
        />
        {state === "shown" &&
          marks.map(([left, top, right, bottom], index) => (
            <span
              key={index}
              className="box"
              style={{
                left: `${left * 100}%`,
                top: `${top * 100}%`,
                width: `${(right - left) * 100}%`,
                height: `${(bottom - top) * 100}%`,
              }}
            />
          ))}
      </div>
    </div>
  );
}

/** Scroll the page, and only the page, to the marked passage, or to the top when nothing is marked. */
function reveal(sheet: HTMLElement | null) {
  if (!sheet) return;
  const mark = sheet.querySelector<HTMLElement>("mark, .box");
  const top = mark ? mark.getBoundingClientRect().top - sheet.getBoundingClientRect().top + sheet.scrollTop : 0;
  sheet.scrollTop = Math.max(0, top - sheet.clientHeight / 3);
}
