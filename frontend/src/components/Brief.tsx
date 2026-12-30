import type { Passage, Result } from "../api";
import { plural } from "../lib/words";
import { type OpenPlace, PlaceName } from "./Common";

/** An answer or a summary, set as a short text with numbered notes. */
export function Brief({ result, gone, onOpen }: { result: Result; gone: ReadonlySet<number>; onOpen: OpenPlace }) {
  return (
    <div className="brief">
      {result.searched_for && (
        <p className="quiet">
          Searched for: <em>{result.searched_for}</em>
        </p>
      )}
      {result.kind !== "brief" && <p className={`verdict ${result.kind}`}>{result.message}</p>}
      {result.statements.map((statement, index) => (
        <p key={index} className="statement">
          {statement.text}
          {statement.notes.map((number) => {
            const note = result.notes[number - 1];
            if (!note) return null;
            return (
              <button
                key={number}
                type="button"
                className="reference"
                disabled={gone.has(note.place.document_id)}
                onClick={() => onOpen(note.place)}
                aria-label={`Note ${number}: open ${note.place.title}`}
              >
                {number}
              </button>
            );
          })}
          {statement.caution && <span className="caution">Check this: {statement.caution}</span>}
        </p>
      ))}
      {result.notes.length > 0 && <Notes result={result} gone={gone} onOpen={onOpen} />}
      {result.removed.length > 0 && (
        <details className="removed" open={result.kind === "declined"}>
          <summary>
            {plural(result.removed.length, "citation")} from the language model did not pass the check
          </summary>
          <ul>
            {result.removed.map((removed, index) => (
              <li key={index}>
                <p>{removed.statement}</p>
                {removed.quote && <p>Its quotation: “{removed.quote}”</p>}
                <p className="quiet">{removed.reason}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
      <Supplied result={result} gone={gone} onOpen={onOpen} />
      {result.kind === "brief" && (
        <p className="quiet colophon">
          Written by {result.model}. Every quotation above was found word for word in its document. Whether the sentence
          follows from it is for you to judge.
        </p>
      )}
    </div>
  );
}

function Notes({ result, gone, onOpen }: { result: Result; gone: ReadonlySet<number>; onOpen: OpenPlace }) {
  return (
    <ol className="notes" aria-label={result.kind === "brief" ? "Notes" : "Sentences from the documents"}>
      {result.notes.map((note) => (
        <li key={note.number}>
          <span className="number">{note.number}</span>
          <div>
            <button
              type="button"
              className="citation"
              disabled={gone.has(note.place.document_id)}
              onClick={() => onOpen(note.place)}
            >
              <q>{note.quote}</q>
              <PlaceName place={note.place} />
            </button>
            {gone.has(note.place.document_id) && <p className="quiet">This document has been deleted.</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Supplied({ result, gone, onOpen }: { result: Result; gone: ReadonlySet<number>; onOpen: OpenPlace }) {
  if (result.passages.length === 0) return null;
  const total = result.passages_total;
  const title =
    total === null
      ? `${plural(result.passages.length, "passage")} considered`
      : `Based on ${result.passages.length} of the ${plural(total, "passage")} in this document`;
  return (
    <details className="supplied" open={result.kind === "declined" && result.removed.length === 0}>
      <summary>{title}</summary>
      <PassageList passages={result.passages} gone={gone} onOpen={onOpen} />
    </details>
  );
}

export function PassageList(props: { passages: Passage[]; gone: ReadonlySet<number>; onOpen: OpenPlace }) {
  return (
    <ul className="passages">
      {props.passages.map((passage) => (
        <li key={`${passage.place.document_id}.${passage.place.start}`}>
          <button
            type="button"
            className="link"
            disabled={props.gone.has(passage.place.document_id)}
            onClick={() => props.onOpen(passage.place)}
          >
            <PlaceName place={passage.place} />
          </button>
        </li>
      ))}
    </ul>
  );
}
