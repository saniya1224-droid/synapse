import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Collection, type DocumentDetail, type DocumentInfo, type Health, isAbort, messageOf } from "../api";
import { codePointLength } from "../lib/spans";
import { date, fileSize, isReady, plural } from "../lib/words";
import { Brief } from "./Brief";
import { Notice, type OpenPlace } from "./Common";

interface Props {
  id: number;
  info: DocumentInfo;
  health: Health;
  collections: Collection[];
  onOpen: OpenPlace;
  onChanged: () => Promise<void>;
  onDeleted: () => void;
}

const NONE: ReadonlySet<number> = new Set();

/** The catalogue card of one document: what it is, what is in it, and a summary. */
export function DocumentRecord({ id, info, health, collections, onOpen, onChanged, onDeleted }: Props) {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [problem, setProblem] = useState("");
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [stage, setStage] = useState("");
  const running = useRef<AbortController | null>(null);

  useEffect(() => {
    const abort = new AbortController();
    api
      .document(id, abort.signal)
      .then(setDetail)
      .catch((error: unknown) => {
        if (!isAbort(error)) setProblem(messageOf(error));
      });
    return () => {
      abort.abort();
      running.current?.abort();
    };
  }, [id]);

  const summarise = async () => {
    const abort = new AbortController();
    running.current = abort;
    setProblem("");
    setStage("Choosing passages…");
    try {
      const summary = await api.summarise(id, abort.signal, (event) => {
        if (event.event === "writing") setStage(`Writing, ${plural(event.characters, "character")} so far…`);
        if (event.event === "stage" && event.stage === "writing") setStage("The language model is reading the passages…");
      });
      setDetail((before) => before && { ...before, summary });
    } catch (error) {
      if (!isAbort(error)) setProblem(messageOf(error));
    }
    setStage("");
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    setProblem("");
    try {
      await api.changeDocument(id, {
        title: text("title"),
        author: text("author"),
        written_on: text("written_on") || null,
        note: text("note"),
        collection_id: Number(text("collection_id")),
      });
      setEditing(false);
      await onChanged();
    } catch (error) {
      setProblem(messageOf(error));
    }
  };

  const remove = async () => {
    try {
      await api.deleteDocument(id);
      onDeleted();
      await onChanged();
    } catch (error) {
      setProblem(messageOf(error));
    }
  };

  const collection = collections.find((item) => item.id === info.collection_id);
  const facts: [string, string][] = [
    ["Author", info.author || "Not given"],
    ["Written", info.written_on ? date(info.written_on) : "Not given"],
    ["Collection", collection?.name ?? ""],
    ["File", `${info.filename}, ${fileSize(info.size)}`],
    ["Added", date(info.added_at)],
    ["Length", `${plural(info.page_count, info.page_kind)}, ${plural(info.passages, "passage")}`],
  ];
  if (info.note) facts.push(["Note", info.note]);
  return (
    <section className="desk record" aria-label="Document">
      <h2 className="title">{info.title}</h2>
      {problem && (
        <Notice title="That did not work." onClose={() => setProblem("")}>
          {problem}
        </Notice>
      )}
      {info.unreadable_pages.length > 0 && (
        <p className="warning">
          <strong>Incomplete:</strong> no text could be read on {info.unreadable_pages.length === 1 ? "page" : "pages"}{" "}
          {info.unreadable_pages.slice(0, 12).join(", ")}
          {info.unreadable_pages.length > 12 && " and others"}. Search and answers do not know what is there.
        </p>
      )}
      {editing ? (
        <form className="inline edit" onSubmit={save}>
          <label>
            Title
            <input name="title" required maxLength={200} defaultValue={info.title} autoFocus />
          </label>
          <label>
            Author
            <input name="author" maxLength={200} defaultValue={info.author} />
          </label>
          <label>
            Written on
            <input name="written_on" type="date" defaultValue={info.written_on ?? ""} />
          </label>
          <label>
            Collection
            <select name="collection_id" defaultValue={info.collection_id}>
              {collections.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Note
            <textarea name="note" rows={2} maxLength={500} defaultValue={info.note} />
          </label>
          <div className="row">
            <button type="submit" className="primary">
              Save
            </button>
            <button type="button" className="plain" onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <>
          <dl className="facts">
            {facts.map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <div className="row">
            <button type="button" className="link" onClick={() => setEditing(true)}>
              Edit details
            </button>
            <a className="link" href={api.fileUrl(id)} target="_blank" rel="noreferrer">
              Open the file
            </a>
            {!confirming && (
              <button type="button" className="link" onClick={() => setConfirming(true)}>
                Delete document
              </button>
            )}
          </div>
          {confirming && (
            <div className="inline" role="group" aria-label="Confirm">
              <p>Delete this document and its file? This cannot be undone. Earlier answers keep their quotations.</p>
              <div className="row">
                <button type="button" autoFocus onClick={() => void remove()}>
                  Delete
                </button>
                <button type="button" className="plain" onClick={() => setConfirming(false)}>
                  Keep
                </button>
              </div>
            </div>
          )}
        </>
      )}

      <h3>Summary</h3>
      {detail?.summary && !stage && <Brief result={detail.summary} gone={NONE} onOpen={onOpen} />}
      {stage ? (
        <div className="row">
          <button type="button" className="primary" onClick={() => running.current?.abort()}>
            Stop
          </button>
          <span role="status">{stage}</span>
        </div>
      ) : (
        <div className="row">
          <button type="button" disabled={!isReady(info) || !health.embedding.ready} onClick={() => void summarise()}>
            {detail?.summary ? "Summarise again" : "Summarise"}
          </button>
          <span className="quiet">
            {!isReady(info) && `Available when the document is prepared, ${info.passages_ready} of ${info.passages} passages so far.`}
            {isReady(info) && !health.llm.configured && "No language model is set up: this picks typical sentences."}
            {isReady(info) && health.llm.configured && !health.llm.is_local && `This sends passages to ${health.llm.host}.`}
          </span>
        </div>
      )}

      {detail && detail.sections.length > 0 && (
        <>
          <h3>Contents</h3>
          <ul className="contents">
            {detail.sections.map((section) => (
              <li key={section.start} style={{ paddingLeft: `${Math.min(section.level - 1, 3) * 1.1}rem` }}>
                <button
                  type="button"
                  className="link"
                  onClick={() =>
                    onOpen({
                      document_id: id,
                      title: info.title,
                      heading: section.title,
                      page_first: section.page,
                      page_last: section.page,
                      page_kind: info.page_kind,
                      start: section.start,
                      end: section.start + codePointLength(section.title),
                    })
                  }
                >
                  {section.title}
                </button>
                <span className="quiet">{section.page}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
