"""Embeds new passages in the background and keeps the vector index in step with the database.

There is no job table. The work to do is always "documents with passages that have no vector from this model", so it can
be found again after a restart.
"""

import logging
import threading

import numpy as np
from sqlalchemy import delete, func, select

from app.core.embedding import Embedder, passage_text
from app.core.vectors import VectorIndex
from app.database import Chunk, Database, Document, Vector

log = logging.getLogger(__name__)

SAVE_EVERY = 32  # passages embedded between two commits, which is also how often progress moves


class Indexer:
    def __init__(self, database: Database, embedder: Embedder) -> None:
        self.embedder = embedder
        self.index = VectorIndex(embedder.name, embedder.dimension)
        self.error = ""
        self._database = database
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, name="indexer", daemon=True)

    def start(self) -> None:
        with self._database.session() as session:
            session.execute(delete(Vector).where(Vector.model != self.embedder.name))
        with self._database.session() as session:
            for document_id in session.scalars(select(Document.id).order_by(Document.id)):
                self._load(document_id)
        self._thread.start()
        self._wake.set()

    def stop(self) -> None:
        self._stopping.set()
        self._wake.set()
        self._thread.join()

    def notify(self) -> None:
        """There is a new document."""
        self._wake.set()

    def redo(self, document_id: int) -> None:
        """The title changed, and it is part of what was embedded."""
        self.forget(document_id)
        with self._database.session() as session:
            own = select(Chunk.id).where(Chunk.document_id == document_id)
            session.execute(delete(Vector).where(Vector.chunk_id.in_(own)))
        self.notify()

    def forget(self, document_id: int) -> None:
        self.index.remove_document(document_id)

    def _run(self) -> None:
        while not self._stopping.is_set():
            self._wake.wait()
            self._wake.clear()
            try:
                while not self._stopping.is_set() and self._embed_some():
                    pass
                self.error = ""
            except Exception as error:
                # The thread has to survive, otherwise every later document would wait for ever.
                log.exception("Indexing failed")
                self.error = f"Indexing stopped: {error}"

    def _embed_some(self) -> bool:
        """Embed the next group of passages of the oldest unfinished document. False when nothing is left."""
        with self._database.session() as session:
            missing = (
                select(Chunk.id, Chunk.document_id, Chunk.heading, Chunk.text, Document.title)
                .join(Document)
                .outerjoin(Vector)
                .where(Vector.chunk_id.is_(None))
                .order_by(Chunk.document_id, Chunk.position)
                .limit(SAVE_EVERY)
            )
            rows = session.execute(missing).all()
        if not rows:
            return False
        document_id = rows[0].document_id
        rows = [row for row in rows if row.document_id == document_id]
        vectors = self.embedder.embed_passages([passage_text(row.title, row.heading, row.text) for row in rows])
        with self._database.session() as session:
            alive = set(session.scalars(select(Chunk.id).where(Chunk.id.in_([row.id for row in rows]))))
            for row, vector in zip(rows, vectors, strict=True):
                if row.id in alive:  # the document can be deleted while its passages are being embedded
                    session.add(
                        Vector(
                            chunk_id=row.id,
                            model=self.embedder.name,
                            dimension=self.embedder.dimension,
                            values=vector.astype("<f4").tobytes(),
                        )
                    )
        self._load(document_id)
        return True

    def _load(self, document_id: int) -> None:
        """Put a document into the searchable index once all of its passages have a vector."""
        with self._database.session() as session:
            total = session.scalar(select(func.count()).where(Chunk.document_id == document_id))
            rows = session.execute(
                select(Vector.chunk_id, Vector.model, Vector.values)
                .join(Chunk)
                .where(Chunk.document_id == document_id)
                .order_by(Chunk.position)
            ).all()
            if not rows or len(rows) != total:
                return
            matrix = np.stack([np.frombuffer(row.values, dtype="<f4") for row in rows])
        self.index.put(rows[0].model, document_id, [row.chunk_id for row in rows], matrix)
        with self._database.session() as session:
            if session.get(Document, document_id) is None:  # deleted while this was running
                self.forget(document_id)
