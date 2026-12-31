"""Answers and summaries: find passages, let the language model write, check every citation."""

import asyncio
import secrets
from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal

from sqlalchemy import select

from app.config import Settings
from app.core.citations import CheckedAnswer, check_answer
from app.core.extracts import candidates, representative
from app.core.prompts import (
    ANSWER_SCHEMA,
    REWRITE_SCHEMA,
    DraftAnswer,
    Message,
    Passage,
    UnreadableReply,
    answer_messages,
    read_answer,
    read_question,
    rewrite_messages,
    summary_messages,
)
from app.core.sentences import split_sentences
from app.database import Chunk, Database, Document
from app.errors import AppError
from app.schemas import AskIn, EntryOut, NoteOut, PassageOut, RemovedOut, Result, StatementOut
from app.services.indexer import Indexer
from app.services.library import Library
from app.services.llm import LlmClient, LlmError
from app.services.places import place_of
from app.services.search import Search

Event = dict[str, Any]
Item = tuple[Chunk, Document]

ANSWER_PASSAGES = 6
SUMMARY_PASSAGES = 10
SUMMARY_SENTENCES = 5
EARLIER_QUESTIONS = 3
REWRITE_TOKENS = 200
# Room for the instructions, and a margin because the tokens are counted with the vocabulary of the embedding model.
PROMPT_OVERHEAD = 700
TOKEN_MARGIN = 1.35

NO_MODEL = "No language model is set up. These are sentences from the documents, not a written answer."
NOT_COVERED = "The documents do not seem to deal with this question. The closest passages are listed below."
NOT_ANSWERED = "The passages that were found do not answer this question."
NOT_VERIFIED = "The language model wrote an answer, but none of its quotations could be found in the documents."


class Answers:
    def __init__(
        self, database: Database, library: Library, search: Search, indexer: Indexer, llm: LlmClient, settings: Settings
    ) -> None:
        self._database = database
        self._library = library
        self._search = search
        self._indexer = indexer
        self._llm = llm
        self._settings = settings

    # --- Questions -------------------------------------------------------------------------------------------------

    def scope(self, request: AskIn) -> list[int] | None:
        """Everything that can be refused is refused here, before the stream has started."""
        if request.inquiry_id is not None:
            self._library.inquiry(request.inquiry_id)
        documents = self._library.document_ids(
            request.collection_id, [request.document_id] if request.document_id is not None else None
        )
        if documents == [] or len(self._indexer.index) == 0:
            raise AppError(409, "nothing_to_search", "There are no documents ready to be searched here.")
        return documents

    async def ask(self, request: AskIn, documents: list[int] | None) -> AsyncIterator[Event]:
        query = request.question
        if request.inquiry_id is not None and self._settings.llm_configured:
            yield {"event": "stage", "stage": "rewriting"}
            query = await self._standalone(request.question, request.inquiry_id)
        yield {"event": "stage", "stage": "searching"}
        items, covered = await asyncio.to_thread(self._retrieve, query, documents)
        yield {"event": "passages", "passages": [self._passage(item).model_dump() for item in items]}

        result: Result | None = None
        if not covered:
            result = Result(kind="declined", message=NOT_COVERED, passages=[self._passage(item) for item in items])
        else:
            async for step in self._write(query, items):
                if isinstance(step, Result):
                    result = step
                else:
                    yield step
        assert result is not None
        result.searched_for = query if query != request.question else ""
        entry = await asyncio.to_thread(
            self._library.record,
            request.question,
            result.model_dump(mode="json"),
            request.collection_id,
            request.inquiry_id,
        )
        done = EntryOut(
            id=entry.id,
            inquiry_id=entry.inquiry_id,
            question=entry.question,
            created_at=entry.created_at,
            result=result,
        )
        yield {"event": "done", "entry": done.model_dump(mode="json")}

    async def answer(self, question: str) -> Result:
        """The same steps without events or history, for the evaluation."""
        items, covered = await asyncio.to_thread(self._retrieve, question, None)
        if covered:
            async for step in self._write(question, items):
                if isinstance(step, Result):
                    return step
        return Result(kind="declined", message=NOT_COVERED, passages=[self._passage(item) for item in items])

    def _retrieve(self, query: str, documents: list[int] | None) -> tuple[list[Item], bool]:
        covered = self._search.is_covered(query, self._settings.min_similarity, documents)
        hits = self._search.find(query, "hybrid", ANSWER_PASSAGES, documents)
        return self._fitting([(hit.chunk, hit.document) for hit in hits]), covered

    async def _standalone(self, question: str, inquiry_id: int) -> str:
        """Replace "it" and "that" with what they mean. If this fails, the question is searched as it was typed."""
        inquiry = await asyncio.to_thread(self._library.inquiry, inquiry_id)
        earlier = [entry.result.get("searched_for") or entry.question for entry in inquiry.entries[-EARLIER_QUESTIONS:]]
        try:
            messages = rewrite_messages(question, earlier)
            reply = [piece async for piece in self._llm.write(messages, REWRITE_SCHEMA, REWRITE_TOKENS)]
            return read_question("".join(reply))
        except (LlmError, UnreadableReply):
            return question

    async def _write(self, question: str, items: list[Item]) -> AsyncIterator[Event | Result]:
        passages = [self._passage(item) for item in items]
        if not self._settings.llm_configured:
            notes = await asyncio.to_thread(self._closest_sentences, question, items)
            yield Result(kind="extracts", message=NO_MODEL, notes=notes, passages=passages)
            return
        messages = answer_messages(question, [_for_prompt(item) for item in items], _tag())
        try:
            async for step in self._draft(messages):
                if not isinstance(step, DraftAnswer):
                    yield step
                    continue
                checked = _check(step, items)
                yield self._result(step.answered, checked, items, passages)
        except (LlmError, UnreadableReply) as error:
            notes = await asyncio.to_thread(self._closest_sentences, question, items)
            yield Result(kind="extracts", message=_fallback(error), notes=notes, passages=passages)

    async def _draft(self, messages: list[Message]) -> AsyncIterator[Event | DraftAnswer]:
        yield {"event": "stage", "stage": "writing"}
        reply: list[str] = []
        length = reported = 0
        async for piece in self._llm.write(messages, ANSWER_SCHEMA, self._settings.llm_answer_tokens):
            reply.append(piece)
            length += len(piece)
            if length - reported >= 40:
                reported = length
                yield {"event": "writing", "characters": length}
        yield {"event": "stage", "stage": "checking"}
        yield read_answer("".join(reply))

    def _result(self, answered: bool, checked: CheckedAnswer, items: list[Item], passages: list[PassageOut]) -> Result:
        removed = [RemovedOut(statement=r.statement, quote=r.quote, reason=r.reason) for r in checked.removed]
        if not answered or not checked.statements:
            message = NOT_VERIFIED if answered else NOT_ANSWERED
            return Result(
                kind="declined",
                message=message,
                removed=removed if answered else [],
                passages=passages,
                model=self._settings.llm_model,
            )
        notes = []
        for number, note in enumerate(checked.notes, 1):
            chunk, document = items[note.passage]
            notes.append(_note(number, chunk, document, chunk.start + note.start, chunk.start + note.end))
        return Result(
            kind="brief",
            statements=[StatementOut(text=s.text, notes=s.notes, caution=s.caution) for s in checked.statements],
            notes=notes,
            removed=removed,
            passages=passages,
            model=self._settings.llm_model,
        )

    def _closest_sentences(self, question: str, items: list[Item]) -> list[NoteOut]:
        """From each passage, the sentence most similar to the question."""
        texts = [(document.title, chunk.heading, chunk.text) for chunk, document in items]
        notes = []
        for number, ((chunk, document), found) in enumerate(
            zip(items, candidates(self._indexer.embedder, question, texts), strict=True), 1
        ):
            start, end = found.best
            notes.append(_note(number, chunk, document, chunk.start + start, chunk.start + end))
        return notes

    # --- Summaries -------------------------------------------------------------------------------------------------

    async def summarise(self, document_id: int) -> AsyncIterator[Event]:
        yield {"event": "stage", "stage": "searching"}
        items, total = await asyncio.to_thread(self._representative, document_id)
        result: Result | None = None
        if self._settings.llm_configured:
            title = items[0][1].title
            try:
                async for step in self._draft(summary_messages(title, [_for_prompt(item) for item in items], _tag())):
                    if isinstance(step, DraftAnswer):
                        checked = _check(step, items)
                        result = self._result(True, checked, items, [])
                    else:
                        yield step
            except (LlmError, UnreadableReply) as error:
                result = await asyncio.to_thread(self._extract_summary, items, _fallback(error))
        else:
            result = await asyncio.to_thread(self._extract_summary, items, NO_MODEL)
        assert result is not None
        result.passages = [self._passage(item) for item in items]
        result.passages_total = total
        await asyncio.to_thread(self._library.update, document_id, {"summary": result.model_dump(mode="json")})
        yield {"event": "done", "summary": result.model_dump(mode="json")}

    def check_ready(self, document_id: int) -> None:
        self._library.get(document_id)
        if not self._indexer.index.vectors_of(document_id)[0]:
            raise AppError(409, "not_ready", "This document is still being prepared. Try again in a moment.")

    def _representative(self, document_id: int) -> tuple[list[Item], int]:
        chunk_ids, vectors = self._indexer.index.vectors_of(document_id)
        chosen = [chunk_ids[row] for row in representative(vectors, SUMMARY_PASSAGES)]
        with self._database.session() as session:
            document = session.get(Document, document_id)
            chunks = session.scalars(select(Chunk).where(Chunk.id.in_(chosen)).order_by(Chunk.position)).all()
            if document is None or not chunks:
                raise AppError(409, "not_ready", "This document changed while it was being read. Try again.")
            return self._fitting([(chunk, document) for chunk in chunks]), len(chunk_ids)

    def _extract_summary(self, items: list[Item], message: str) -> Result:
        """The most typical sentences, at most one from each passage, in the order of the document."""
        spans = [
            (row, span)
            for row, (chunk, _) in enumerate(items)
            for span in split_sentences(chunk.text, 0, len(chunk.text))
        ]
        vectors = self._indexer.embedder.embed_passages([items[row][0].text[a:b] for row, (a, b) in spans])
        centre = vectors.mean(axis=0)
        best: dict[int, tuple[float, tuple[int, int]]] = {}
        for (row, span), vector in zip(spans, vectors, strict=True):
            score = float(vector @ centre)
            if row not in best or score > best[row][0]:
                best[row] = (score, span)
        rows = sorted(sorted(best, key=lambda row: -best[row][0])[:SUMMARY_SENTENCES])
        notes = [
            _note(number, *items[row], items[row][0].start + best[row][1][0], items[row][0].start + best[row][1][1])
            for number, row in enumerate(rows, 1)
        ]
        return Result(kind="extracts", message=message, notes=notes)

    # --- Shared ----------------------------------------------------------------------------------------------------

    def _fitting(self, items: Sequence[Item]) -> list[Item]:
        """As many passages as the context of the model holds. Ollama cuts longer prompts without telling anyone."""
        room = (self._settings.llm_context_tokens - self._settings.llm_answer_tokens - PROMPT_OVERHEAD) / TOKEN_MARGIN
        kept: list[Item] = []
        for chunk, document in items:
            room -= self._indexer.embedder.count_tokens(f"{document.title} {chunk.heading} {chunk.text}") + 15
            if room < 0 and kept:
                break
            kept.append((chunk, document))
        return kept

    def _passage(self, item: Item) -> PassageOut:
        chunk, document = item
        return PassageOut(place=place_of(chunk, document), text=chunk.text)


def _note(number: int, chunk: Chunk, document: Document, start: int, end: int) -> NoteOut:
    quote = chunk.text[start - chunk.start : end - chunk.start]
    return NoteOut(number=number, place=place_of(chunk, document, start, end), quote=quote)


def _for_prompt(item: Item) -> Passage:
    chunk, document = item
    page: Literal["page", "part"] = "part" if document.page_kind == "part" else "page"
    written_on = f"written {document.written_on}" if document.written_on else ""
    return Passage(document.title, chunk.heading, f"{page} {chunk.page_first}", chunk.text, written_on)


def _check(draft: DraftAnswer, items: list[Item]) -> CheckedAnswer:
    labels = [f"{document.title} {document.written_on or ''} {chunk.heading}" for chunk, document in items]
    return check_answer(draft.statements, [chunk.text for chunk, _ in items], labels)


def _tag() -> str:
    return f"passage-{secrets.token_hex(4)}"


def _fallback(error: Exception) -> str:
    text = str(error) if isinstance(error, LlmError) else "The reply of the language model could not be read."
    return f"{text} These are sentences from the documents instead."
