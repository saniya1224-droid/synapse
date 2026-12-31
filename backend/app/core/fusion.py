"""Reciprocal rank fusion (Cormack, Clarke and Büttcher, SIGIR 2009)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Vote:
    rank: int
    points: float


@dataclass(frozen=True, slots=True)
class Fused:
    item: int
    score: float
    votes: dict[str, Vote]


def reciprocal_rank_fusion(rankings: Mapping[str, Sequence[int]], k: int) -> list[Fused]:
    """Join several rankings into one. Each list gives an item 1 / (k + rank); an item missing from a list gets nothing.

    Only ranks are used, so the lists may be scored on scales that have nothing to do with each other.

    `k` has to fit the length of the lists. A first place in one list should be worth more than two last places:
    1 / (k + 1) > 2 / (k + depth), which means k < depth - 2. The paper used k = 60 with lists 1000 deep.
    """
    votes: dict[int, dict[str, Vote]] = {}
    for name, ranking in rankings.items():
        for rank, item in enumerate(ranking, 1):
            votes.setdefault(item, {})[name] = Vote(rank, 1 / (k + rank))
    fused = [Fused(item, sum(vote.points for vote in given.values()), given) for item, given in votes.items()]
    return sorted(fused, key=lambda f: (-f.score, min(vote.rank for vote in f.votes.values()), f.item))
