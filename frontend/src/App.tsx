import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Collection, type DocumentInfo, type Health, messageOf, type Place } from "./api";
import { AskDesk } from "./components/AskDesk";
import { Notice, type OpenPlace } from "./components/Common";
import { CompareDesk } from "./components/CompareDesk";
import { DocumentRecord } from "./components/DocumentRecord";
import { FindDesk } from "./components/FindDesk";
import { Library } from "./components/Library";
import { Reader } from "./components/Reader";
import type { Desk, Position } from "./lib/location";
import { useView } from "./lib/useView";
import { isReady } from "./lib/words";

type Area = "library" | "desk" | "page";

const DESKS: { desk: Desk; name: string }[] = [
  { desk: "ask", name: "Ask" },
  { desk: "find", name: "Find" },
  { desk: "compare", name: "Compare" },
];
const AREAS: { area: Area; name: string }[] = [
  { area: "library", name: "Library" },
  { area: "desk", name: "Desk" },
  { area: "page", name: "Page" },
];

interface Shelf {
  health: Health;
  collections: Collection[];
  documents: DocumentInfo[];
}

function positionOf(place: Place): Position {
  return { document: place.document_id, page: place.page_first, start: place.start, end: place.end };
}

export function App() {
  const [view, change] = useView();
  const [shelf, setShelf] = useState<Shelf | null>(null);
  const [problem, setProblem] = useState("");
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  // On a narrow screen only one of the three areas fits.
  const [area, setArea] = useState<Area>("desk");

  const refresh = useCallback(async () => {
    try {
      const [health, collections, documents] = await Promise.all([api.health(), api.collections(), api.documents()]);
      setShelf({ health, collections, documents });
      setProblem("");
    } catch (error) {
      setProblem(messageOf(error));
    }
  }, []);

  useEffect(() => {
    // The rule cannot see that the state changes only after the server has answered.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
  }, [refresh]);

  const preparing = shelf?.documents.some((item) => !isReady(item)) ?? false;
  useEffect(() => {
    if (!preparing) return;
    const timer = setInterval(() => void refresh(), 1000);
    return () => clearInterval(timer);
  }, [preparing, refresh]);

  const changed = useCallback(async () => {
    await refresh();
    setVersion((number) => number + 1);
  }, [refresh]);

  const openPlace: OpenPlace = useCallback(
    (place) => {
      change({ reader: positionOf(place) });
      setArea("page");
    },
    [change],
  );

  const setInquiry = useCallback(
    (inquiry: number | null, source?: Place | null) =>
      change(({ reader }) => {
        if (source) return { inquiry, reader: positionOf(source) };
        // A mark left over from another question would look like the source of this one.
        return source === null && reader ? { inquiry, reader: { ...reader, start: null, end: null } } : { inquiry };
      }),
    [change],
  );
  const ids = useMemo(() => new Set(shelf?.documents.map((item) => item.id)), [shelf?.documents]);

  if (!shelf)
    return (
      <main className="opening">
        <h1>Synapse</h1>
        {problem ? (
          <>
            <Notice title="The library cannot be opened.">{problem}</Notice>
            <button type="button" onClick={() => void refresh()}>
              Try again
            </button>
          </>
        ) : (
          <p role="status">Opening the library…</p>
        )}
      </main>
    );

  const { health, collections, documents } = shelf;
  const collection = collections.find((item) => item.id === view.collection) ?? null;
  const where = collection?.name ?? "all documents";
  const record = documents.find((item) => item.id === view.record) ?? null;
  const desk = view.desk === "document" && !record ? "ask" : view.desk;

  const openRecord = (id: number) => {
    const reader: Position =
      view.reader?.document === id ? view.reader : { document: id, page: 1, start: null, end: null };
    change({ desk: "document", record: id, reader });
    setArea("desk");
  };

  const addSamples = async () => {
    setAdding(true);
    try {
      const added = await api.addSamples();
      await refresh();
      change({ collection: added[0]?.collection_id ?? null });
    } catch (error) {
      setProblem(messageOf(error));
    }
    setAdding(false);
  };

  const createFirst = async () => {
    try {
      const created = await api.createCollection("My documents");
      await refresh();
      change({ collection: created.id });
      setArea("library");
    } catch (error) {
      setProblem(messageOf(error));
    }
  };

  return (
    <div className="room" data-area={area}>
      <header className="masthead">
        <h1>Synapse</h1>
        <nav aria-label="Desks">
          {DESKS.map((item) => (
            <button
              key={item.desk}
              type="button"
              aria-current={desk === item.desk ? "page" : undefined}
              onClick={() => {
                change({ desk: item.desk });
                setArea("desk");
              }}
            >
              {item.name}
            </button>
          ))}
        </nav>
        <p className="model">
          {health.llm.configured ? (
            <>
              Answers by {health.llm.model}, {health.llm.is_local ? "on this computer" : <strong>at {health.llm.host}</strong>}
            </>
          ) : (
            "No language model: extracts only"
          )}
        </p>
      </header>
      <nav className="areas" aria-label="Areas">
        {AREAS.map((item) => (
          <button key={item.area} type="button" aria-current={area === item.area ? "page" : undefined} onClick={() => setArea(item.area)}>
            {item.name}
          </button>
        ))}
      </nav>

      <Library
        health={health}
        collections={collections}
        documents={documents}
        collection={collection?.id ?? null}
        opened={view.reader?.document ?? null}
        onCollection={(id) => change({ collection: id })}
        onDocument={openRecord}
        onChanged={changed}
      />

      <main>
        {problem && (
          <Notice title="The library may be out of date." onClose={() => setProblem("")}>
            {problem}
          </Notice>
        )}
        {!health.embedding.ready && <Notice title="Search is not available.">{health.embedding.message}</Notice>}
        {health.embedding.ready && health.embedding.message && (
          <Notice title="New documents are not being prepared.">{health.embedding.message}</Notice>
        )}
        {documents.length === 0 && (
          <section className="welcome">
            <h2>The library is empty</h2>
            <p>
              Add PDF or text files, ask about them, and every answer will point to the passage it came from. The files stay
              on this computer.
            </p>
            <div className="row">
              {collections.length === 0 && (
                <button type="button" className="primary" onClick={() => void createFirst()}>
                  Start a collection
                </button>
              )}
              <button type="button" disabled={adding || !health.embedding.ready} onClick={() => void addSamples()}>
                {adding ? "Adding the samples…" : "Add sample documents"}
              </button>
            </div>
            <p className="quiet">
              The samples are 15 documents of Tarnholt Instruments, a company invented for this project.
            </p>
          </section>
        )}
        {/* All desks stay in place, so that a search or a running question survives a look at another desk. */}
        <AskDesk
          hidden={desk !== "ask"}
          health={health}
          collection={collection?.id ?? null}
          collectionName={where}
          inquiryId={view.inquiry}
          documents={ids}
          onInquiry={setInquiry}
          onOpen={openPlace}
        />
        <FindDesk
          hidden={desk !== "find"}
          collection={collection?.id ?? null}
          collectionName={where}
          empty={documents.length === 0}
          onOpen={openPlace}
        />
        <CompareDesk hidden={desk !== "compare"} documents={documents} onOpen={openPlace} />
        {desk === "document" && record && (
          <DocumentRecord
            key={record.id}
            id={record.id}
            info={record}
            health={health}
            collections={collections}
            onOpen={openPlace}
            onChanged={changed}
            onDeleted={() => change({ desk: "ask", record: null, reader: null })}
          />
        )}
      </main>

      <Reader position={view.reader} version={version} onMove={(reader) => change({ reader })} onOpenRecord={openRecord} />
    </div>
  );
}
