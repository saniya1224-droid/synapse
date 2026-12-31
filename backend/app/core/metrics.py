"""Ranking measures. An evidence item is a stretch of a document that a passage must contain to count as relevant."""

import math
from collections.abc import Sequence

# For each result in rank order: which evidence items (numbered from 0) that passage contains.
Hits = Sequence[frozenset[int]]


def recall_at(hits: Hits, evidence: int, k: int) -> float:
    """The share of the evidence found in the first k results."""
    return len(frozenset().union(*hits[:k])) / evidence


def reciprocal_rank(hits: Hits) -> float:
    return next((1 / rank for rank, found in enumerate(hits, 1) if found), 0.0)


def ndcg_at(hits: Hits, evidence: int, k: int) -> float:
    """Normalised discounted cumulative gain.

    A result earns one point for each evidence item that no earlier result contained, divided by log2(rank + 1).
    Overlapping passages can hold the same evidence, and counting it twice would push the score over 1.
    """
    seen: set[int] = set()
    gained = 0.0
    for rank, found in enumerate(hits[:k], 1):
        gained += len(found - seen) / math.log2(rank + 1)
        seen |= found
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(evidence, k) + 1))
    return min(1.0, gained / ideal)
