import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Entry, type Health, type Inquiry, type InquiryInfo, isAbort, messageOf, type Passage, type Place, type StreamEvent } from "../api";
import { date, plural } from "../lib/words";
import { Brief, PassageList } from "./Brief";
import { Notice, type OpenPlace } from "./Common";

interface Props {
  hidden: boolean;
  health: Health;
  collection: number | null;
  collectionName: string;
  inquiryId: number | null;
  documents: ReadonlySet<number>;
  /** Shows an inquiry. `source` is the page to open with it; null takes the mark off the page that is open. */
  onInquiry: (id: number | null, source?: Place | null) => void;
  onOpen: OpenPlace;
}

interface Work {
  question: string;
  stage: string;
  passages: Passage[];
}

const NONE: ReadonlySet<number> = new Set();

const STAGES = {
  rewriting: "Reading the question together with the earlier ones…",
  searching: "Searching the documents…",
  writing: "The language model is reading the passages…",
  checking: "Checking every quotation…",
};

export function AskDesk({ hidden, health, collection, collectionName, inquiryId, documents, onInquiry, onOpen }: Props) {
  const [question, setQuestion] = useState("");
  const [work, setWork] = useState<Work | null>(null);
  const [problem, setProblem] = useState("");
  const [inquiry, setInquiry] = useState<Inquiry | null>(null);
  const [history, setHistory] = useState<InquiryInfo[]>([]);
  const running = useRef<AbortController | null>(null);
  const newest = useRef<HTMLHeadingElement>(null);

  const loadHistory = () =>
    api
      .inquiries()
      .then(setHistory)
      .catch((error: unknown) => setProblem(messageOf(error)));

  useEffect(() => {
    void loadHistory();
    return () => running.current?.abort();
  }, []);

  useEffect(() => {
    if (inquiryId === null) return;
    const abort = new AbortController();
    api
      .inquiry(inquiryId, abort.signal)
      .then(setInquiry)
      .catch((error: unknown) => {
        if (isAbort(error)) return;
        setProblem(messageOf(error));
        onInquiry(null);
      });
    return () => abort.abort();
  }, [inquiryId, onInquiry]);

  const current = inquiry && inquiry.id === inquiryId ? inquiry : null;

  const follow = (event: StreamEvent) => {
    setWork((before) => {
      if (!before) return before;
      if (event.event === "stage") return { ...before, stage: STAGES[event.stage] };
      if (event.event === "writing") return { ...before, stage: `Writing, ${plural(event.characters, "character")} so far…` };
      if (event.event === "passages") return { ...before, passages: event.passages };
      return before;
    });
  };

  const ask = async (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (text.length < 2 || work) return;
    const abort = new AbortController();
    running.current = abort;
    setProblem("");
    setWork({ question: text, stage: STAGES.searching, passages: [] });
    try {
      const input = { question: text, collection_id: collection, inquiry_id: inquiryId };
      const entry: Entry = await api.ask(input, abort.signal, follow);
      setQuestion("");
      if (current) setInquiry({ ...current, entries: [...current.entries, entry] });
      else
        setInquiry({
          id: entry.inquiry_id,
          title: entry.question,
          collection_id: collection,
          created_at: entry.created_at,
          entries: [entry],
        });
      onInquiry(entry.inquiry_id, entry.result.notes[0]?.place ?? null);
      void loadHistory();
      requestAnimationFrame(() => newest.current?.focus());
    } catch (error) {
      if (!isAbort(error)) setProblem(messageOf(error));
    } finally {
      setWork(null);
      running.current = null;
    }
  };

  const remove = async (id: number) => {
    try {
      await api.deleteInquiry(id);
      if (id === inquiryId) onInquiry(null);
      await loadHistory();
    } catch (error) {
      setProblem(messageOf(error));
    }
  };

  const gone = (entry: Entry) =>
    new Set(
      [...entry.result.notes, ...entry.result.passages]
        .map((item) => item.place.document_id)
        .filter((id) => !documents.has(id)),
    );

  const form = (
    <form className="question" onSubmit={ask}>
      <label htmlFor="question">{current ? "Ask a further question" : "Question"}</label>
      <textarea
        id="question"
        rows={2}
        maxLength={500}
        value={question}
        disabled={work !== null}
        placeholder={current ? "And when does it expire?" : "How many days of leave can be carried over?"}
        onChange={(event) => setQuestion(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }
        }}
      />
      <div className="row">
        {/* The keys matter. Without them React turns the clicked Stop button into the submit button before the browser has
            finished the click, and the browser then submits the form: Stop would ask the question again. */}
        {work ? (
          <button key="stop" type="button" className="primary" onClick={() => running.current?.abort()}>
            Stop
          </button>
        ) : (
          <button key="ask" type="submit" className="primary" disabled={question.trim().length < 2 || documents.size === 0}>
            Ask
          </button>
        )}
        <span className="quiet">in {collectionName}</span>
      </div>
      {health.llm.configured && !health.llm.is_local && (
        <p className="warning">
          <strong>Leaves this computer:</strong> asking sends passages from your documents to {health.llm.host}.
        </p>
      )}
      {!health.llm.configured && (
        <p className="quiet">
          No language model is set up, so you will get the closest sentences from the documents and not a written answer.
        </p>
      )}
    </form>
  );

  return (
    <section className="desk" hidden={hidden} aria-label="Ask">
      {problem && (
        <Notice title="That did not work." onClose={() => setProblem("")}>
          {problem}
        </Notice>
      )}
      {current ? (
        <>
          <button type="button" className="link back" onClick={() => onInquiry(null)}>
            ← All inquiries
          </button>
          {current.entries.map((entry, index) => (
            <article key={entry.id} className="entry">
              <h2 tabIndex={-1} ref={index === current.entries.length - 1 ? newest : null}>
                {entry.question}
              </h2>
              <Brief result={entry.result} gone={gone(entry)} onOpen={onOpen} />
            </article>
          ))}
        </>
      ) : null}
      {!current && form}
      {work && (
        <article className="entry working">
          <h2>{work.question}</h2>
          <p role="status">{work.stage}</p>
          {work.passages.length > 0 && (
            <>
              <p className="quiet">Found so far:</p>
              <PassageList passages={work.passages} gone={NONE} onOpen={onOpen} />
            </>
          )}
        </article>
      )}
      {current && form}
      {!current && !work && history.length > 0 && (
        <section className="history">
          <h2>Earlier inquiries</h2>
          <ul>
            {history.map((item) => (
              <li key={item.id}>
                <button type="button" className="link" onClick={() => onInquiry(item.id, null)}>
                  {item.title}
                </button>
                <span className="quiet">
                  {date(item.created_at)}, {plural(item.entries, "question")}
                </span>
                <button type="button" className="plain" aria-label={`Delete the inquiry “${item.title}”`} onClick={() => void remove(item.id)}>
                  Delete
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
