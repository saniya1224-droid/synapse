import { type FormEvent, useRef, useState } from "react";
import { api, type Collection, type DocumentInfo, type Health, messageOf } from "../api";
import { isReady, plural } from "../lib/words";
import { Notice } from "./Common";

interface Props {
  health: Health;
  collections: Collection[];
  documents: DocumentInfo[];
  collection: number | null;
  opened: number | null;
  onCollection: (id: number | null) => void;
  onDocument: (id: number) => void;
  onChanged: () => Promise<void>;
}

interface Refusal {
  name: string;
  reason: string;
}

export function Library({ health, collections, documents, collection, opened, onCollection, onDocument, onChanged }: Props) {
  const [name, setName] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [adding, setAdding] = useState("");
  const [refusals, setRefusals] = useState<Refusal[]>([]);
  const [problem, setProblem] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const current = collections.find((item) => item.id === collection) ?? null;
  const target = current ?? collections[0] ?? null;
  const shown = current ? documents.filter((item) => item.collection_id === current.id) : documents;

  const attempt = async (action: () => Promise<void>) => {
    setProblem("");
    try {
      await action();
    } catch (error) {
      setProblem(messageOf(error));
    }
  };

  const add = async (files: File[]) => {
    if (!target) return;
    const refused: Refusal[] = [];
    for (const [index, file] of files.entries()) {
      setAdding(`Reading ${file.name} (${index + 1} of ${files.length})…`);
      try {
        // Checked here as well, so that a huge file is not sent for nothing.
        if (file.size > health.limits.max_file_mb * 1024 * 1024)
          refused.push({ name: file.name, reason: `It is over the limit of ${health.limits.max_file_mb} MB.` });
        else await api.addDocument(file, target.id);
      } catch (error) {
        refused.push({ name: file.name, reason: messageOf(error) });
      }
    }
    setRefusals(refused);
    setAdding("");
    await onChanged();
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    void attempt(async () => {
      const created = await api.createCollection(name ?? "");
      setName(null);
      await onChanged();
      onCollection(created.id);
    });
  };

  const rename = (event: FormEvent) => {
    event.preventDefault();
    if (!current) return;
    void attempt(async () => {
      await api.renameCollection(current.id, renaming ?? "");
      setRenaming(null);
      await onChanged();
    });
  };

  const remove = () => {
    if (!current) return;
    void attempt(async () => {
      await api.deleteCollection(current.id);
      setConfirming(false);
      onCollection(null);
      await onChanged();
    });
  };

  const choose = (id: number | null) => {
    setConfirming(false);
    setRenaming(null);
    onCollection(id);
  };

  return (
    <nav
      className="library"
      aria-label="Library"
      onDragOver={(event) => event.preventDefault()}
      onDrop={(event) => {
        event.preventDefault();
        if (!adding && health.embedding.ready) void add([...event.dataTransfer.files]);
      }}
    >
      {problem && (
        <Notice title="That did not work." onClose={() => setProblem("")}>
          {problem}
        </Notice>
      )}
      <h2>Collections</h2>
      <ul className="collections">
        <li>
          <button type="button" aria-current={collection === null} onClick={() => choose(null)}>
            All documents <span className="tally">{documents.length}</span>
          </button>
        </li>
        {collections.map((item) => (
          <li key={item.id}>
            <button type="button" aria-current={collection === item.id} onClick={() => choose(item.id)}>
              {item.name} <span className="tally">{item.documents}</span>
            </button>
          </li>
        ))}
      </ul>
      {name === null ? (
        <div className="row">
          <button type="button" className="link" onClick={() => setName("")}>
            New collection
          </button>
          {current && renaming === null && !confirming && (
            <>
              <button
                type="button"
                className="link"
                aria-label={`Rename the collection ${current.name}`}
                onClick={() => setRenaming(current.name)}
              >
                Rename
              </button>
              <button
                type="button"
                className="link"
                aria-label={`Delete the collection ${current.name}`}
                onClick={() => setConfirming(true)}
              >
                Delete
              </button>
            </>
          )}
        </div>
      ) : (
        <form onSubmit={create} className="inline">
          <label htmlFor="new-collection">Name of the new collection</label>
          <input id="new-collection" autoFocus maxLength={80} value={name} onChange={(event) => setName(event.target.value)} />
          <div className="row">
            <button type="submit" disabled={!name.trim()}>
              Create
            </button>
            <button type="button" className="plain" onClick={() => setName(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {current && renaming !== null && (
        <form onSubmit={rename} className="inline">
          <label htmlFor="rename-collection">New name</label>
          <input id="rename-collection" autoFocus maxLength={80} value={renaming} onChange={(event) => setRenaming(event.target.value)} />
          <div className="row">
            <button type="submit" disabled={!renaming.trim()}>
              Save
            </button>
            <button type="button" className="plain" onClick={() => setRenaming(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {current && confirming && (
        <div className="inline" role="group" aria-label="Confirm">
          <p>
            Delete “{current.name}” and its {plural(current.documents, "document")}? This cannot be undone.
          </p>
          <div className="row">
            <button type="button" autoFocus onClick={remove}>
              Delete
            </button>
            <button type="button" className="plain" onClick={() => setConfirming(false)}>
              Keep
            </button>
          </div>
        </div>
      )}

      <h2>Documents</h2>
      {target && (
        <div className="add">
          <input
            ref={picker}
            type="file"
            multiple
            accept=".pdf,.txt"
            hidden
            onChange={(event) => {
              const files = [...(event.target.files ?? [])];
              event.target.value = "";
              if (files.length > 0) void add(files);
            }}
          />
          <button type="button" disabled={adding !== "" || !health.embedding.ready} onClick={() => picker.current?.click()}>
            Add documents
          </button>
          <p className="quiet" role="status">
            {adding || `PDF or TXT, up to ${health.limits.max_file_mb} MB, into ${target.name}. You can also drop files here.`}
          </p>
        </div>
      )}
      {refusals.length > 0 && (
        <div className="notice" role="alert">
          <ul>
            {refusals.map((item) => (
              <li key={item.name}>
                <strong>{item.name}</strong> was not added. {item.reason}
              </li>
            ))}
          </ul>
          <button type="button" className="plain" onClick={() => setRefusals([])}>
            Dismiss
          </button>
        </div>
      )}
      {shown.length === 0 && <p className="quiet">There is nothing here yet.</p>}
      <ul className="documents">
        {shown.map((item) => (
          <li key={item.id}>
            <button type="button" aria-current={opened === item.id} onClick={() => onDocument(item.id)}>
              <span className="name">{item.title}</span>
              <span className="quiet">
                {isReady(item)
                  ? `${item.kind.toUpperCase()}, ${plural(item.page_count, item.page_kind)}`
                  : `Preparing, ${item.passages_ready} of ${item.passages} passages`}
              </span>
            </button>
          </li>
        ))}
      </ul>

    </nav>
  );
}
