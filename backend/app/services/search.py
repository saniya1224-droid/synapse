"""Keyword, semantic and hybrid search, with the reasons for every rank."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.fusion import reciprocal_rank_fusion
from app.core.keywords import codes, match_expression
from app.database import Chunk, Database, Document
from app.services.indexer import Indexer

Mode = Literal["keyword", "semantic", "hybrid"]

# How many results of each list are joined, and the constant of the fusion formula. Chosen on the tuning questions; see
# docs/EVALUATION.md. Deeper lists let passages that are mediocre in both push out one that is first in only one.
FUSION_DEPTH = 10
FUSION_K = 5

MARK_START, MARK_END = "\x02", "\x03"


@dataclass(frozen=True, slots=True)
class KeywordMatch:
    chunk_id: int
    score: float  # BM25, larger is better


@dataclass(frozen=True, slots=True)
class Place:
    """Where one method put a passage, and the points this place gave it in the hybrid ranking."""

    rank: int
    score: float  # BM25 or cosine similarity
    points: float


@dataclass(frozen=True, slots=True)
class Hit:
    chunk: Chunk
    document: Document
    rank: int
    keyword: Place | None
    semantic: Place | None
    fused: float
    # Where the words of the query are in the passage, as offsets into its text.
    matches: list[tuple[int, int]] = field(default_factory=list)


class Search:
    def __init__(self, database: Database, indexer: Indexer, k: int = FUSION_K, depth: int = FUSION_DEPTH) -> None:
        self._database = database
        self._indexer = indexer
        self._k = k
        self._depth = depth

    def keyword(self, query: str, limit: int, documents: Collection[int] | None = None) -> list[KeywordMatch]:
        expression = match_expression(query)
        if expression is None:
            return []
        # bm25() is negative in FTS5, with the best match lowest.
        scope = "" if documents is None else f"AND c.document_id IN ({','.join(str(int(d)) for d in documents)})"
        statement = text(
            f"""SELECT c.id, -bm25(chunk_fts) AS score FROM chunk_fts JOIN chunks c ON c.id = chunk_fts.rowid
                WHERE chunk_fts MATCH :expression {scope} ORDER BY score DESC, c.id LIMIT :limit"""
        )
        with self._database.session() as session:
            rows = session.execute(statement, {"expression": expression, "limit": limit}).all()
        return [KeywordMatch(row.id, row.score) for row in rows]

    def semantic(self, query: str, limit: int, documents: Collection[int] | None = None) -> list[tuple[int, float]]:
        return self._indexer.index.search(self._indexer.embedder.embed_query(query), limit, documents)

    def is_covered(self, query: str, threshold: float, documents: Collection[int] | None = None) -> bool:
        """Whether the documents seem to deal with this at all: one passage is similar enough, or has a code from it.

        A bare code means little to a language model, so its similarity is low even when the passage about it exists.
        """
        nearest = self.semantic(query, 1, documents)
        if nearest and nearest[0][1] >= threshold:
            return True
        return any(self.keyword(f'"{code}"', 1, documents) for code in codes(query))

    def find(self, query: str, mode: Mode, limit: int, documents: Collection[int] | None = None) -> list[Hit]:
        """Both lists are always computed, so that a result can say how the other method ranked it."""
        length = max(limit, self._depth)
        scores = {
            "keyword": {match.chunk_id: match.score for match in self.keyword(query, length, documents)},
            "semantic": dict(self.semantic(query, length, documents)),
        }
        rankings = {name: list(found) for name, found in scores.items()}
        fused = {
            item.item: item
            for item in reciprocal_rank_fusion({n: r[: self._depth] for n, r in rankings.items()}, self._k)
        }
        order = list(fused)[:limit] if mode == "hybrid" else rankings[mode][:limit]

        def place(method: str, chunk_id: int) -> Place | None:
            if chunk_id not in scores[method]:
                return None
            vote = fused[chunk_id].votes.get(method) if chunk_id in fused else None
            return Place(rankings[method].index(chunk_id) + 1, scores[method][chunk_id], vote.points if vote else 0.0)

        with self._database.session() as session:
            chunks = {chunk.id: chunk for chunk in session.scalars(select(Chunk).where(Chunk.id.in_(order)))}
            owner_ids = {chunk.document_id for chunk in chunks.values()}
            owners = {d.id: d for d in session.scalars(select(Document).where(Document.id.in_(owner_ids)))}
            matches = _matches(session, match_expression(query), order)
        # A document deleted during the search simply drops out.
        found = [chunk_id for chunk_id in order if chunk_id in chunks and chunks[chunk_id].document_id in owners]
        return [
            Hit(
                chunk=chunks[chunk_id],
                document=owners[chunks[chunk_id].document_id],
                rank=rank,
                keyword=place("keyword", chunk_id),
                semantic=place("semantic", chunk_id),
                fused=fused[chunk_id].score if chunk_id in fused else 0.0,
                matches=matches.get(chunk_id, []),
            )
            for rank, chunk_id in enumerate(found, 1)
        ]


def explain(hit: Hit, mode: Mode) -> str:
    """One or two sentences on why a passage is where it is."""
    words = f"number {hit.keyword.rank} by words" if hit.keyword else "not in the list by words"
    meaning = f"number {hit.semantic.rank} by meaning" if hit.semantic else "not in the list by meaning"
    if mode == "keyword":
        return f"{words.capitalize()}. For comparison: {meaning}."
    if mode == "semantic":
        return f"{meaning.capitalize()}. For comparison: {words}."
    votes = [place for place in (hit.keyword, hit.semantic) if place and place.points]
    parts = " + ".join(f"1/{round(1 / place.points)}" for place in votes)
    return f"{words.capitalize()} and {meaning}. Points: {parts} = {hit.fused:.3f}."


def _matches(session: Session, expression: str | None, chunk_ids: Sequence[int]) -> dict[int, list[tuple[int, int]]]:
    """Ask FTS5 which words matched. It marks them in the text, and the marks are turned into offsets."""
    if expression is None or not chunk_ids:
        return {}
    statement = text(
        f"""SELECT rowid, highlight(chunk_fts, 1, :a, :b) AS marked FROM chunk_fts
            WHERE chunk_fts MATCH :expression AND rowid IN ({",".join(str(int(i)) for i in chunk_ids)})"""
    )
    rows = session.execute(statement, {"a": MARK_START, "b": MARK_END, "expression": expression})
    return {row.rowid: _spans(row.marked) for row in rows}


def _spans(marked: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    offset = start = 0
    for character in marked:
        if character == MARK_START:
            start = offset
        elif character == MARK_END:
            spans.append((start, offset))
        else:
            offset += 1
    return spans
