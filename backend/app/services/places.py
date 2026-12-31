"""Describe where a stretch of text is, for the interface."""

from app.core.cleaning import PageSpan, page_at
from app.database import Chunk, Document
from app.schemas import Place


def place_of(chunk: Chunk, document: Document, start: int | None = None, end: int | None = None) -> Place:
    """The place of a passage, or of some words inside it."""
    first, last = chunk.start if start is None else start, chunk.end if end is None else end
    page_first, page_last = chunk.page_first, chunk.page_last
    if page_first != page_last:
        pages = [PageSpan(*page) for page in document.pages]
        page_first, page_last = page_at(pages, first), page_at(pages, last - 1)
    return Place(
        document_id=document.id,
        title=document.title,
        heading=chunk.heading,
        page_first=page_first,
        page_last=page_last,
        page_kind="part" if document.page_kind == "part" else "page",
        start=first,
        end=last,
    )
