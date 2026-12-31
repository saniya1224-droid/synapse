"""Choose what to quote without a language model: passages for a document, and sentences for a question."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.core.embedding import Embedder, Vectors, normalised, passage_text
from app.core.sentences import split_sentences

BALANCE = 0.7  # weight of being typical, against being different from what is already chosen


def representative(vectors: Vectors, limit: int) -> list[int]:
    """Rows that are typical of the whole but not of each other, in their original order.

    Maximal marginal relevance: each step takes the row with the best balance of similarity to the average of all rows
    and dissimilarity to the rows taken before. Without the second part, every choice would be about the main subject.
    """
    if len(vectors) <= limit:
        return list(range(len(vectors)))
    typical = vectors @ normalised(vectors.mean(axis=0))
    repeated = np.zeros(len(vectors), dtype=np.float32)
    chosen: list[int] = []
    for _ in range(limit):
        value = BALANCE * typical - (1 - BALANCE) * repeated
        value[chosen] = -np.inf
        best = int(value.argmax())
        chosen.append(best)
        repeated = np.maximum(repeated, vectors @ vectors[best])
    return sorted(chosen)


@dataclass(frozen=True, slots=True)
class Candidates:
    """The sentences of one passage, and how similar each is to the question in two readings."""

    spans: list[tuple[int, int]]
    alone: Vectors  # the sentence by itself
    placed: Vectors  # the sentence under its title and headings, the way passages are indexed

    @property
    def best(self) -> tuple[int, int]:
        """The sentence with the highest sum of both.

        Alone, "Up to six unused days may be carried into the next year" does not say that it is about leave, and a
        sentence that repeats the word wins. Placed, all sentences of a passage become more alike. Each reading makes
        mistakes the other does not; the tuning questions are where the two were compared.
        """
        return self.spans[int((self.alone + self.placed).argmax())]


def candidates(embedder: Embedder, question: str, passages: Sequence[tuple[str, str, str]]) -> list[Candidates]:
    """For each passage, given as title, heading and text."""
    spans = [split_sentences(text, 0, len(text)) for _, _, text in passages]
    sentences = [text[a:b] for (_, _, text), own in zip(passages, spans, strict=True) for a, b in own]
    if not sentences:
        return []
    placed = [
        passage_text(title, heading, text[a:b])
        for (title, heading, text), own in zip(passages, spans, strict=True)
        for a, b in own
    ]
    scores = embedder.embed_passages([*sentences, *placed]) @ embedder.embed_query(question)
    found, at = [], 0
    for own in spans:
        rows = slice(at, at + len(own))
        found.append(Candidates(own, scores[: len(sentences)][rows], scores[len(sentences) :][rows]))
        at += len(own)
    return found
