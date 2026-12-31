"""Add, read and delete documents and collections."""

import hashlib
from dataclasses import astuple
from pathlib import Path, PurePath

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.chunking import chunk_document
from app.core.cleaning import clean_document, page_at
from app.core.embedding import Embedder
from app.core.ingestion import DocumentError, ReadLimits, read_document
from app.database import Chunk, Collection, Database, Document, Entry, Inquiry, Vector
from app.errors import AppError, not_found
from app.samples import Sample


class Library:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._settings = settings

    # --- Collections -----------------------------------------------------------------------------------------------

    def collections(self) -> list[tuple[Collection, int]]:
        with self._database.session() as session:
            rows = session.execute(
                select(Collection, func.count(Document.id))
                .outerjoin(Document)
                .group_by(Collection.id)
                .order_by(Collection.name)
            )
            return [(collection, count) for collection, count in rows]

    def create_collection(self, name: str) -> Collection:
        collection = Collection(name=name)
        try:
            with self._database.session() as session:
                session.add(collection)
        except IntegrityError as error:
            raise _name_taken(name) from error
        return collection

    def rename_collection(self, collection_id: int, name: str) -> None:
        try:
            with self._database.session() as session:
                _get_collection(session, collection_id).name = name
        except IntegrityError as error:
            raise _name_taken(name) from error

    def delete_collection(self, collection_id: int) -> list[int]:
        """Deletes the documents in it too. Returns their ids."""
        with self._database.session() as session:
            collection = _get_collection(session, collection_id)
            documents = session.execute(
                select(Document.id, Document.sha256, Document.kind).where(Document.collection_id == collection_id)
            ).all()
            session.delete(collection)
        for row in documents:
            self._path(row.sha256, row.kind).unlink(missing_ok=True)
        return [row.id for row in documents]

    # --- Documents -------------------------------------------------------------------------------------------------

    def documents(self, collection_id: int | None = None) -> list[tuple[Document, int, int]]:
        """Every document with its number of passages and how many of them have a vector."""
        statement = (
            select(Document, func.count(Chunk.id), func.count(Vector.chunk_id))
            .outerjoin(Chunk, Chunk.document_id == Document.id)
            .outerjoin(Vector, Vector.chunk_id == Chunk.id)
            .group_by(Document.id)
            .order_by(func.lower(Document.title), Document.id)
        )
        if collection_id is not None:
            statement = statement.where(Document.collection_id == collection_id)
        with self._database.session() as session:
            return [(document, chunks, vectors) for document, chunks, vectors in session.execute(statement)]

    def document_ids(self, collection_id: int | None, document_ids: list[int] | None = None) -> list[int] | None:
        """The documents to search, or None for all of them."""
        if collection_id is None and not document_ids:
            return None
        with self._database.session() as session:
            statement = select(Document.id)
            if collection_id is not None:
                _get_collection(session, collection_id)
                statement = statement.where(Document.collection_id == collection_id)
            if document_ids:
                statement = statement.where(Document.id.in_(document_ids))
            return list(session.scalars(statement))

    def add(
        self, data: bytes, filename: str, collection_id: int, embedder: Embedder, sample: Sample | None = None
    ) -> int:
        """Read, clean and cut a file, and store all of it or nothing. A sample brings its own title and author."""
        settings = self._settings
        filename = PurePath(filename.replace("\\", "/")).name[-255:]
        if len(data) > settings.max_file_bytes:
            raise AppError(413, "file_too_large", f"This file is over the limit of {settings.max_file_mb} MB.")
        digest = hashlib.sha256(data).hexdigest()
        self._refuse_duplicate(digest)
        try:
            raw = read_document(
                data, filename, ReadLimits(settings.max_pages, settings.max_characters, settings.read_seconds)
            )
        except DocumentError as error:
            raise AppError(422, error.code, error.message) from error
        clean = clean_document(raw)
        # The title is embedded in front of every passage, so it shares the budget with it.
        title = sample.title if sample else raw.title or _title_from(filename)
        budget = settings.chunk_tokens - embedder.count_tokens(title)
        chunks = chunk_document(clean, embedder.count_tokens, budget, settings.chunk_overlap)

        document = Document(
            collection_id=collection_id,
            title=title,
            author=sample.author if sample else raw.author,
            written_on=sample.written_on if sample else raw.written_on,
            filename=filename,
            kind=raw.kind,
            sha256=digest,
            size=len(data),
            page_count=len(clean.pages),
            page_kind=clean.page_kind,
            unreadable_pages=raw.unreadable_pages,
            text=clean.text,
            pages=[(page.number, page.start, page.end) for page in clean.pages],
            blocks=[list(astuple(block)) for block in clean.blocks],
            source=clean.source.tobytes(),
        )
        path = self._path(digest, raw.kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            with self._database.session() as session:
                _get_collection(session, collection_id)
                session.add(document)
                session.flush()
                session.add_all(
                    Chunk(
                        document_id=document.id,
                        position=position,
                        start=chunk.start,
                        end=chunk.end,
                        page_first=page_at(clean.pages, chunk.start),
                        page_last=page_at(clean.pages, chunk.end - 1),
                        heading=chunk.heading,
                        text=clean.text[chunk.start : chunk.end],
                    )
                    for position, chunk in enumerate(chunks)
                )
        except IntegrityError:
            # The same file arrived twice at the same moment. The file on disk belongs to the other request.
            self._refuse_duplicate(digest)
            raise
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return document.id

    def get(self, document_id: int) -> Document:
        with self._database.session() as session:
            return _get_document(session, document_id)

    def content(self, document_id: int) -> Document:
        """A document with its text, pages and blocks loaded."""
        with self._database.session() as session:
            document = _get_document(session, document_id)
            _ = document.text, document.pages, document.blocks, document.source
            return document

    def update(self, document_id: int, changes: dict[str, object]) -> None:
        with self._database.session() as session:
            document = _get_document(session, document_id)
            if "collection_id" in changes:
                _get_collection(session, changes["collection_id"])
            for name, value in changes.items():
                setattr(document, name, value)

    def delete(self, document_id: int) -> None:
        with self._database.session() as session:
            document = _get_document(session, document_id)
            path = self._path(document.sha256, document.kind)
            session.delete(document)
        path.unlink(missing_ok=True)

    def file(self, document_id: int) -> tuple[Document, Path]:
        document = self.get(document_id)
        path = self._path(document.sha256, document.kind)
        if not path.is_file():
            raise AppError(410, "file_missing", "The original file is no longer on disk. The text is still available.")
        return document, path

    def _path(self, digest: str, kind: str) -> Path:
        return self._settings.files_dir / f"{digest}.{kind}"

    def _refuse_duplicate(self, digest: str) -> None:
        with self._database.session() as session:
            existing = session.scalar(select(Document).where(Document.sha256 == digest))
            if existing:
                raise AppError(
                    409,
                    "duplicate",
                    f"This file is already here as “{existing.title}” in {existing.collection.name}.",
                    {"document_id": existing.id, "collection_id": existing.collection_id},
                )

    # --- History ---------------------------------------------------------------------------------------------------

    def inquiries(self, limit: int = 100) -> list[tuple[Inquiry, int]]:
        with self._database.session() as session:
            rows = session.execute(
                select(Inquiry, func.count(Entry.id))
                .outerjoin(Entry)
                .group_by(Inquiry.id)
                .order_by(Inquiry.id.desc())
                .limit(limit)
            )
            return [(inquiry, count) for inquiry, count in rows]

    def inquiry(self, inquiry_id: int) -> Inquiry:
        with self._database.session() as session:
            inquiry = session.get(Inquiry, inquiry_id)
            if inquiry is None:
                raise not_found("inquiry")
            _ = inquiry.entries
            return inquiry

    def delete_inquiry(self, inquiry_id: int) -> None:
        with self._database.session() as session:
            inquiry = session.get(Inquiry, inquiry_id)
            if inquiry is None:
                raise not_found("inquiry")
            session.delete(inquiry)

    def record(
        self, question: str, result: dict[str, object], collection_id: int | None, inquiry_id: int | None
    ) -> Entry:
        """Add an entry to an inquiry, or start a new inquiry with it."""
        with self._database.session() as session:
            inquiry = session.get(Inquiry, inquiry_id) if inquiry_id is not None else None
            if inquiry is None:
                title = question if len(question) <= 120 else question[:119].rstrip() + "…"
                inquiry = Inquiry(title=title, collection_id=collection_id)
                session.add(inquiry)
                session.flush()
            entry = Entry(inquiry_id=inquiry.id, question=question, result=result)
            session.add(entry)
            session.flush()
            return entry


def _get_collection(session: Session, collection_id: object) -> Collection:
    collection = session.get(Collection, collection_id)
    if collection is None:
        raise not_found("collection")
    return collection


def _get_document(session: Session, document_id: int) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise not_found("document")
    return document


def _name_taken(name: str) -> AppError:
    return AppError(409, "name_taken", f"There is already a collection called “{name}”.")


def _title_from(filename: str) -> str:
    stem = PurePath(filename).stem.replace("_", " ").replace("-", " ")
    return " ".join(stem.split())[:200] or filename
