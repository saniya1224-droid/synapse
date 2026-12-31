"""What the API accepts and returns."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- State ---------------------------------------------------------------------------------------------------------


class EmbeddingState(BaseModel):
    ready: bool
    model: str
    message: str


class LlmState(BaseModel):
    configured: bool
    model: str
    host: str
    is_local: bool


class Limits(BaseModel):
    max_file_mb: int
    max_pages: int


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    embedding: EmbeddingState
    llm: LlmState
    limits: Limits


# --- Library -------------------------------------------------------------------------------------------------------


class CollectionIn(Input):
    name: Name


class CollectionOut(BaseModel):
    id: int
    name: str
    documents: int


class DocumentChanges(Input):
    title: Title | None = None
    author: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    written_on: date | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    collection_id: int | None = None


class DocumentOut(BaseModel):
    id: int
    collection_id: int
    title: str
    author: str
    written_on: date | None
    note: str
    filename: str
    kind: Literal["pdf", "txt"]
    size: int
    added_at: datetime
    page_count: int
    page_kind: Literal["page", "part"]
    unreadable_pages: list[int]
    passages: int
    passages_ready: int  # the document takes part in semantic search when this equals `passages`


class SectionOut(BaseModel):
    title: str
    level: int
    page: int
    start: int


class Place(BaseModel):
    """A stretch of a document. Offsets count Unicode code points of its clean text."""

    document_id: int
    title: str
    heading: str
    page_first: int
    page_last: int
    page_kind: Literal["page", "part"]
    start: int
    end: int


class BlockOut(BaseModel):
    kind: Literal["heading", "paragraph", "item", "row"]
    level: int
    start: int
    text: str
    continued: bool  # the block began on the page before


class PageOut(BaseModel):
    document_id: int
    number: int
    start: int
    end: int
    blocks: list[BlockOut]


class BoxesOut(BaseModel):
    boxes: list[tuple[float, float, float, float]]


# --- Search --------------------------------------------------------------------------------------------------------


class SearchIn(Input):
    query: Query
    mode: Literal["keyword", "semantic", "hybrid"] = "hybrid"
    collection_id: int | None = None
    document_id: int | None = None
    limit: int = Field(default=10, ge=1, le=20)


class RankOut(BaseModel):
    rank: int
    score: float
    points: float


class HitOut(BaseModel):
    rank: int
    place: Place
    text: str
    matches: list[tuple[int, int]]
    keyword: RankOut | None
    semantic: RankOut | None
    fused: float
    why: str


class SearchOut(BaseModel):
    mode: Literal["keyword", "semantic", "hybrid"]
    hits: list[HitOut]


# --- Answers -------------------------------------------------------------------------------------------------------


class AskIn(Input):
    question: Query
    collection_id: int | None = None
    document_id: int | None = None
    inquiry_id: int | None = None


class PassageOut(BaseModel):
    place: Place
    text: str


class NoteOut(BaseModel):
    number: int
    place: Place
    quote: str


class StatementOut(BaseModel):
    text: str
    notes: list[int]
    caution: str


class RemovedOut(BaseModel):
    statement: str
    quote: str
    reason: str


class Result(BaseModel):
    """An answer or a summary, as shown and as stored.

    brief: written by the language model, every note checked.
    extracts: no model wrote anything; the notes are sentences picked from the documents.
    declined: there is no answer, and `message` says why.
    """

    kind: Literal["brief", "extracts", "declined"]
    message: str = ""
    statements: list[StatementOut] = []
    notes: list[NoteOut] = []
    removed: list[RemovedOut] = []
    passages: list[PassageOut] = []
    searched_for: str = ""
    model: str = ""
    passages_total: int | None = None  # summaries: how many passages the document has


class EntryOut(BaseModel):
    id: int
    inquiry_id: int
    question: str
    created_at: datetime
    result: Result


class InquiryOut(BaseModel):
    id: int
    title: str
    collection_id: int | None
    created_at: datetime
    entries: int


class InquiryDetail(BaseModel):
    id: int
    title: str
    collection_id: int | None
    created_at: datetime
    entries: list[EntryOut]


class DocumentDetail(DocumentOut):
    sections: list[SectionOut]
    summary: Result | None


# --- Comparison ----------------------------------------------------------------------------------------------------


class CompareIn(Input):
    left_id: int
    right_id: int


class SentenceOut(BaseModel):
    place: Place
    text: str
    marks: list[tuple[int, int]]  # words that differ, as offsets into `text`


class ChangeOut(BaseModel):
    kind: Literal["same", "changed", "removed", "added"]
    left: SentenceOut | None
    right: SentenceOut | None


class SectionPairOut(BaseModel):
    left: str | None
    right: str | None
    similarity: float | None
    changes: list[ChangeOut]


class CompareOut(BaseModel):
    left: DocumentOut
    right: DocumentOut
    sections: list[SectionPairOut]
    counts: dict[Literal["same", "changed", "removed", "added"], int]


# --- Errors --------------------------------------------------------------------------------------------------------


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorOut(BaseModel):
    error: ErrorBody
