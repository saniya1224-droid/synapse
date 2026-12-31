"""Search, answers, summaries, comparison and history."""

import json
import logging
from collections import Counter
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.api.library import one_document
from app.api.state import LibraryDep, ReadyDep
from app.schemas import (
    AskIn,
    CompareIn,
    CompareOut,
    EntryOut,
    HitOut,
    InquiryDetail,
    InquiryOut,
    RankOut,
    Result,
    SearchIn,
    SearchOut,
)
from app.services.answers import Event
from app.services.places import place_of
from app.services.search import Place, explain

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


@router.post("/search")
def search(body: SearchIn, ready: ReadyDep, library: LibraryDep) -> SearchOut:
    documents = library.document_ids(body.collection_id, [body.document_id] if body.document_id is not None else None)
    hits = ready.search.find(body.query, body.mode, body.limit, documents)
    return SearchOut(
        mode=body.mode,
        hits=[
            HitOut(
                rank=hit.rank,
                place=place_of(hit.chunk, hit.document),
                text=hit.chunk.text,
                matches=hit.matches,
                keyword=_rank(hit.keyword),
                semantic=_rank(hit.semantic),
                fused=hit.fused,
                why=explain(hit, body.mode),
            )
            for hit in hits
        ],
    )


def _rank(place: Place | None) -> RankOut | None:
    return RankOut(rank=place.rank, score=place.score, points=place.points) if place else None


@router.post("/ask")
async def ask(body: AskIn, ready: ReadyDep) -> StreamingResponse:
    documents = await run_in_threadpool(ready.answers.scope, body)
    return _stream(ready.answers.ask(body, documents))


@router.post("/documents/{document_id}/summary")
async def summarise(document_id: int, ready: ReadyDep) -> StreamingResponse:
    await run_in_threadpool(ready.answers.check_ready, document_id)
    return _stream(ready.answers.summarise(document_id))


def _stream(events: AsyncIterator[Event]) -> StreamingResponse:
    """One JSON object per line. When the reader goes away, the generator is cancelled, and with it the model."""

    async def lines() -> AsyncIterator[str]:
        try:
            async for event in events:
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception:
            # The status line was sent long ago, so the failure has to travel inside the stream.
            log.exception("A stream failed")
            error = {"code": "internal_error", "message": "Something went wrong on the server. Nothing was saved."}
            yield json.dumps({"event": "error", "error": error}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.post("/compare")
def compare(body: CompareIn, ready: ReadyDep, library: LibraryDep) -> CompareOut:
    sections = ready.comparer.compare(body.left_id, body.right_id)
    counts = Counter(change.kind for section in sections for change in section.changes)
    return CompareOut(
        left=one_document(library, body.left_id),
        right=one_document(library, body.right_id),
        sections=sections,
        counts={kind: counts[kind] for kind in ("same", "changed", "removed", "added")},
    )


@router.get("/inquiries")
def list_inquiries(library: LibraryDep) -> list[InquiryOut]:
    return [
        InquiryOut(
            id=inquiry.id,
            title=inquiry.title,
            collection_id=inquiry.collection_id,
            created_at=inquiry.created_at,
            entries=count,
        )
        for inquiry, count in library.inquiries()
    ]


@router.get("/inquiries/{inquiry_id}")
def get_inquiry(inquiry_id: int, library: LibraryDep) -> InquiryDetail:
    inquiry = library.inquiry(inquiry_id)
    return InquiryDetail(
        id=inquiry.id,
        title=inquiry.title,
        collection_id=inquiry.collection_id,
        created_at=inquiry.created_at,
        entries=[
            EntryOut(
                id=entry.id,
                inquiry_id=inquiry.id,
                question=entry.question,
                created_at=entry.created_at,
                result=Result.model_validate(entry.result),
            )
            for entry in inquiry.entries
        ],
    )


@router.delete("/inquiries/{inquiry_id}", status_code=204)
def delete_inquiry(inquiry_id: int, library: LibraryDep) -> None:
    library.delete_inquiry(inquiry_id)
