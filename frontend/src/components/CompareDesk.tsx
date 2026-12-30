import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Change, type ChangeKind, type Comparison, type DocumentInfo, isAbort, messageOf, type SectionPair, type Sentence } from "../api";
import { isReady, pageLabel } from "../lib/words";
import { Marked, Notice, type OpenPlace } from "./Common";

interface Props {
  hidden: boolean;
  documents: DocumentInfo[];
  onOpen: OpenPlace;
}

const KINDS: Record<ChangeKind, string> = {
  changed: "Changed",
  removed: "Only in the first",
  added: "Only in the second",
  same: "The same",
};

export function CompareDesk({ hidden, documents, onOpen }: Props) {
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [showSame, setShowSame] = useState(false);
  const [result, setResult] = useState<Comparison | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const running = useRef<AbortController | null>(null);
  const ready = documents.filter(isReady);

  useEffect(() => () => running.current?.abort(), []);

  const compare = async (event: FormEvent) => {
    event.preventDefault();
    const abort = new AbortController();
    running.current = abort;
    setBusy(true);
    setProblem("");
    setResult(null);
    try {
      setResult(await api.compare(Number(left), Number(right), abort.signal));
    } catch (error) {
      if (!isAbort(error)) setProblem(messageOf(error));
    }
    setBusy(false);
  };

  const options = ready.map((item) => (
    <option key={item.id} value={item.id}>
      {item.title}
    </option>
  ));
  return (
    <section className="desk" hidden={hidden} aria-label="Compare">
      <form className="question" onSubmit={compare}>
        <h2>Compare two documents</h2>
        <div className="choices">
          <label>
            First
            <select value={left} onChange={(event) => setLeft(event.target.value)}>
              <option value="">Choose a document</option>
              {options}
            </select>
          </label>
          <label>
            Second
            <select value={right} onChange={(event) => setRight(event.target.value)}>
              <option value="">Choose a document</option>
              {options}
            </select>
          </label>
        </div>
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !left || !right || left === right}>
            {busy ? "Comparing…" : "Compare"}
          </button>
          {left !== "" && left === right && <span className="quiet">Choose two different documents.</span>}
        </div>
        <p className="quiet">
          Sections are paired by what they say, then sentence by sentence. No language model is used; everything shown is
          quoted.
        </p>
      </form>
      {problem && (
        <Notice title="The documents could not be compared." onClose={() => setProblem("")}>
          {problem}
        </Notice>
      )}
      {result && (
        <>
          <p className="counts" role="status">
            {(Object.keys(KINDS) as ChangeKind[]).map((kind) => (
              <span key={kind}>
                {KINDS[kind]}: <strong>{result.counts[kind]}</strong>
              </span>
            ))}
          </p>
          <label className="check">
            <input type="checkbox" checked={showSame} onChange={(event) => setShowSame(event.target.checked)} />
            Show sentences that are the same
          </label>
          <div className="comparison">
            <div className="columns head">
              <p>{result.left.title}</p>
              <p>{result.right.title}</p>
            </div>
            {result.sections.map((section, index) => (
              <SectionRows key={index} section={section} showSame={showSame} onOpen={onOpen} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function SectionRows({ section, showSame, onOpen }: { section: SectionPair; showSame: boolean; onOpen: OpenPlace }) {
  const shown = section.changes.filter((change) => showSame || change.kind !== "same");
  return (
    <section>
      <div className="columns names">
        <h3>{section.left ?? <span className="quiet">No matching section</span>}</h3>
        <h3>{section.right ?? <span className="quiet">No matching section</span>}</h3>
      </div>
      {shown.length === 0 && <p className="quiet">No differences.</p>}
      {shown.map((change, index) => (
        <ChangeRow key={index} change={change} onOpen={onOpen} />
      ))}
    </section>
  );
}

function ChangeRow({ change, onOpen }: { change: Change; onOpen: OpenPlace }) {
  return (
    <div className={`change ${change.kind}`}>
      <p className="kind">{KINDS[change.kind]}</p>
      <div className="columns">
        <Side sentence={change.left} as="del" onOpen={onOpen} />
        <Side sentence={change.right} as="ins" onOpen={onOpen} />
      </div>
    </div>
  );
}

function Side({ sentence, as, onOpen }: { sentence: Sentence | null; as: "ins" | "del"; onOpen: OpenPlace }) {
  if (!sentence) return <p className="quiet nothing">Nothing similar</p>;
  return (
    <button type="button" className="citation" onClick={() => onOpen(sentence.place)}>
      <span className="quoted">
        <Marked text={sentence.text} marks={sentence.marks} as={as} />
      </span>
      <span className="place">{pageLabel(sentence.place)}</span>
    </button>
  );
}
