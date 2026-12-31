"""SQLite tables and connection settings."""

from array import array
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Dialect, ForeignKey, LargeBinary, String, Text, create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.core.cleaning import Block, CleanDocument, PageSpan


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite drops the time zone, so it is put back when a value is read."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.astimezone(UTC).replace(tzinfo=None) if value else None

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.replace(tzinfo=UTC) if value else None


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Collection(Base):
    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80, collation="NOCASE"), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=now)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    author: Mapped[str] = mapped_column(String(200), default="")
    written_on: Mapped[date | None]
    note: Mapped[str] = mapped_column(String(500), default="")
    filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(3))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    size: Mapped[int]
    added_at: Mapped[datetime] = mapped_column(UtcDateTime, default=now)
    page_count: Mapped[int]
    page_kind: Mapped[str] = mapped_column(String(4))
    unreadable_pages: Mapped[list[int]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text, deferred=True)
    pages: Mapped[list[tuple[int, int, int]]] = mapped_column(JSON)  # number, start, end
    blocks: Mapped[list[list[Any]]] = mapped_column(JSON, deferred=True)
    source: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    collection: Mapped[Collection] = relationship()

    def clean(self) -> CleanDocument:
        source = array("i")
        source.frombytes(self.source)
        return CleanDocument(
            text=self.text,
            pages=[PageSpan(*page) for page in self.pages],
            blocks=[Block(*block) for block in self.blocks],
            source=source,
            page_kind="part" if self.page_kind == "part" else "page",
        )


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    start: Mapped[int]
    end: Mapped[int]
    page_first: Mapped[int]
    page_last: Mapped[int]
    heading: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship()


class Vector(Base):
    __tablename__ = "vectors"

    chunk_id: Mapped[int] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(String(80))
    dimension: Mapped[int]
    values: Mapped[bytes] = mapped_column(LargeBinary)


class Inquiry(Base):
    __tablename__ = "inquiries"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    collection_id: Mapped[int | None] = mapped_column(ForeignKey("collections.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=now)

    entries: Mapped[list["Entry"]] = relationship(order_by="Entry.id", passive_deletes=True)


class Entry(Base):
    __tablename__ = "entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    inquiry_id: Mapped[int] = mapped_column(ForeignKey("inquiries.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=now)


# The full-text index stores no text of its own (`content='chunks'`). The triggers keep it equal to the table, whichever
# way a row is added or removed, including a cascade from a deleted document.
FULL_TEXT = [
    """CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
        heading, text, content='chunks', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2')""",
    """CREATE TRIGGER IF NOT EXISTS chunks_added AFTER INSERT ON chunks BEGIN
        INSERT INTO chunk_fts(rowid, heading, text) VALUES (new.id, new.heading, new.text); END""",
    """CREATE TRIGGER IF NOT EXISTS chunks_deleted AFTER DELETE ON chunks BEGIN
        INSERT INTO chunk_fts(chunk_fts, rowid, heading, text) VALUES ('delete', old.id, old.heading, old.text); END""",
]


class Database:
    def __init__(self, url: str) -> None:
        self.engine: Engine = create_engine(url)
        event.listen(self.engine, "connect", _configure)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def create(self) -> None:
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            for statement in FULL_TEXT:
                connection.execute(text(statement))

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions() as session, session.begin():
            yield session

    def close(self) -> None:
        self.engine.dispose()


def _configure(connection: Any, _: object) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA journal_mode = WAL")  # lets a search read while the indexer writes
    cursor.execute("PRAGMA busy_timeout = 5000")
    cursor.close()
