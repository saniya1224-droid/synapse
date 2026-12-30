import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Hit, isAbort, messageOf, type Mode, type Rank } from "../api";
import { plural } from "../lib/words";
import { Marked, Notice, type OpenPlace, PlaceName } from "./Common";

interface Props {
  hidden: boolean;
  collection: number | null;
  collectionName: string;
  empty: boolean;
  onOpen: OpenPlace;
}

const MODES: { mode: Mode; name: string; help: string }[] = [
  { mode: "hybrid", name: "Both", help: "Joins the two lists by rank. Good for most searches." },
  { mode: "keyword", name: "Words", help: "The words themselves, in any form. Best for codes and names. “Quotes” keep a phrase together." },
  { mode: "semantic", name: "Meaning", help: "Passages that say something similar, even in other words." },
];

export function FindDesk({ hidden, collection, collectionName, empty, onOpen }: Props) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>("hybrid");
  const [found, setFound] = useState<{ query: string; mode: Mode; where: string; hits: Hit[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const running = useRef<AbortController | null>(null);

  useEffect(() => () => running.current?.abort(), []);

  const search = async (chosen: Mode) => {
    const text = query.trim();
    if (text.length < 2) return;
    running.current?.abort();
    const abort = new AbortController();
    running.current = abort;
    setBusy(true);
    setProblem("");
    try {
      const { hits } = await api.search(text, chosen, collection, abort.signal);
      setFound({ query: text, mode: chosen, where: collectionName, hits });
    } catch (error) {
      if (isAbort(error)) return;
      setProblem(messageOf(error));
    }
    if (running.current === abort) setBusy(false);
  };

  return (
    <section className="desk" hidden={hidden} aria-label="Find">
      <form
        className="question"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void search(mode);
        }}
      >
        <label htmlFor="query">Find passages</label>
        <input
          id="query"
          type="search"
          maxLength={500}
          value={query}
          placeholder="E-204, or: no signal from the sensor"
          onChange={(event) => setQuery(event.target.value)}
        />
        <fieldset>
          <legend>Search by</legend>
          {MODES.map((item) => (
            <label key={item.mode}>
              <input
                type="radio"
                name="mode"
                checked={mode === item.mode}
                onChange={() => {
                  setMode(item.mode);
                  if (found) void search(item.mode);
                }}
              />
              {item.name}
            </label>
          ))}
        </fieldset>
        <p className="quiet">{MODES.find((item) => item.mode === mode)?.help}</p>
        <div className="row">
          <button type="submit" className="primary" disabled={busy || empty || query.trim().length < 2}>
            {busy ? "Searching…" : "Find"}
          </button>
          <span className="quiet">in {collectionName}</span>
        </div>
      </form>
      {problem && (
        <Notice title="The search did not work." onClose={() => setProblem("")}>
          {problem}
        </Notice>
      )}
      {found && (
        <div aria-live="polite" aria-busy={busy}>
          <h2 className="count">
            {found.hits.length === 0 ? "Nothing found" : plural(found.hits.length, "passage")} for “{found.query}” in {found.where}
          </h2>
          {found.hits.length === 0 && (
            <p className="quiet">
              {found.mode === "keyword"
                ? "None of these words is in the documents. Try searching by meaning."
                : "There is no document here that is ready to be searched."}
            </p>
          )}
          <ol className="index">
            {found.hits.map((hit) => (
              <li key={`${hit.place.document_id}.${hit.place.start}`}>
                <span className="number">{hit.rank}</span>
                <div>
                  <button type="button" className="link" onClick={() => onOpen(hit.place)}>
                    <PlaceName place={hit.place} />
                  </button>
                  <p className="passage">
                    <Marked text={hit.text} marks={hit.matches} as="b" />
                  </p>
                  <details>
                    <summary>
                      <Scores hit={hit} />
                    </summary>
                    <p>{hit.why}</p>
                  </details>
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}

function Scores({ hit }: { hit: Hit }) {
  return (
    <span className="scores">
      <Score name="Words" rank={hit.keyword} unit="BM25" digits={1} />
      <Score name="Meaning" rank={hit.semantic} unit="cosine" digits={2} />
    </span>
  );
}

function Score({ name, rank, unit, digits }: { name: string; rank: Rank | null; unit: string; digits: number }) {
  return (
    <span>
      {name}: {rank ? `no. ${rank.rank}, ${unit} ${rank.score.toFixed(digits)}` : "not listed"}
    </span>
  );
}
