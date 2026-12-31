"""The questions, and the sample library they are asked of."""

import json
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from app.config import Settings
from app.core.embedding import Embedder
from app.core.metrics import Hits
from app.database import Chunk, Database, Document
from app.samples import read_samples
from app.services.indexer import Indexer
from app.services.library import Library
from app.services.search import Search

FOLDER = Path(__file__).parent


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    kind: str
    text: str
    evidence: list[tuple[str, str]]  # file stem and the exact words that answer the question
    expects: list[str]  # what a correct written answer contains; "a|b" accepts either

    @property
    def answerable(self) -> bool:
        return bool(self.evidence)


def read_questions(name: str) -> list[Question]:
    rows = json.loads((FOLDER / f"questions_{name}.json").read_text(encoding="utf-8"))
    return [
        Question(
            row["id"],
            row["kind"],
            row["question"],
            [(e["document"], e["quote"]) for e in row["evidence"]],
            row["expects"],
        )
        for row in rows
    ]


@dataclass(frozen=True, slots=True)
class Passage:
    document: str
    start: int
    end: int


class Bench:
    """The sample documents in a database of their own."""

    def __init__(self, database: Database, library: Library, indexer: Indexer) -> None:
        self.database = database
        self.indexer = indexer
        self.library = library
        self.search = Search(database, indexer)
        with database.session() as session:
            documents = {d.id: (Path(d.filename).stem, d.text) for d in session.scalars(select(Document))}
            self.passages = {
                c.id: Passage(documents[c.document_id][0], c.start, c.end) for c in session.scalars(select(Chunk))
            }
        self._texts = dict(documents.values())

    def evidence_spans(self, question: Question) -> list[Passage]:
        spans = []
        for document, quote in question.evidence:
            start = self._texts[document].index(quote)
            spans.append(Passage(document, start, start + len(quote)))
        return spans

    def hits(self, question: Question, ranking: list[int]) -> Hits:
        """For each result, which evidence it holds completely. Half a sentence is not an answer."""
        spans = self.evidence_spans(question)
        return [
            frozenset(
                number
                for number, span in enumerate(spans)
                if span.document == self.passages[chunk].document
                and self.passages[chunk].start <= span.start
                and span.end <= self.passages[chunk].end
            )
            for chunk in ranking
        ]


@contextmanager
def open_bench(embedder: Embedder, chunk_tokens: int = 220, chunk_overlap: int = 40) -> Iterator[Bench]:
    """Add the sample files through the same code as an upload, wait for the vectors, and clean up afterwards."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings = Settings(data_dir=Path(folder), chunk_tokens=chunk_tokens, chunk_overlap=chunk_overlap)
        database = Database(settings.database_url)
        database.create()
        library = Library(database, settings)
        collection = library.create_collection("Evaluation")
        for sample in read_samples(settings.corpus_dir):
            library.add(sample.path.read_bytes(), sample.path.name, collection.id, embedder, sample)
        indexer = Indexer(database, embedder)
        indexer.start()
        try:
            with database.session() as session:
                total = len(session.scalars(select(Chunk.id)).all())
            while len(indexer.index) < total:
                if indexer.error:
                    raise RuntimeError(indexer.error)
                time.sleep(0.05)
            yield Bench(database, library, indexer)
        finally:
            indexer.stop()
            database.close()
