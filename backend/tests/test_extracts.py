"""Which sentence is shown when there is no language model."""

from collections.abc import Sequence

import numpy as np

from app.core.embedding import Vectors
from app.core.extracts import Candidates, candidates
from tests.helpers import StandInEmbedder


class Recorder(StandInEmbedder):
    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed_passages(self, texts: Sequence[str]) -> Vectors:
        self.seen.extend(texts)
        return super().embed_passages(texts)


def similarities(*values: float) -> Vectors:
    return np.array(values, dtype=np.float32)


def test_both_readings_decide_together() -> None:
    # The first sentence wins alone and the third wins under its headings. The second is good in both.
    found = Candidates([(0, 5), (6, 9), (10, 20)], similarities(0.70, 0.65, 0.40), similarities(0.50, 0.68, 0.70))
    assert found.best == (6, 9)


def test_each_sentence_is_compared_alone_and_under_its_headings() -> None:
    embedder = Recorder()
    [found] = candidates(embedder, "leave", [("Handbook", "Leave", "Ask early. Six days move on.")])
    assert found.spans == [(0, 10), (11, 28)]
    assert embedder.seen[:4] == [
        "Ask early.",
        "Six days move on.",
        "Handbook\nLeave\nAsk early.",
        "Handbook\nLeave\nSix days move on.",
    ]


def test_passages_keep_their_own_sentences() -> None:
    """The scores of all passages come from one call to the model, so they have to be handed out again correctly."""
    passages = [
        ("A", "", "The harbour is closed. Ferries leave at noon. Tickets are sold on board."),
        ("B", "", "Ferries are blue."),
        ("C", "", "Lunch is at one. The last ferries leave at ten."),
    ]
    found = candidates(StandInEmbedder(), "When do ferries leave?", passages)
    chosen = [text[slice(*own.best)] for (_, _, text), own in zip(passages, found, strict=True)]
    assert chosen == ["Ferries leave at noon.", "Ferries are blue.", "The last ferries leave at ten."]


def test_nothing_to_choose_from() -> None:
    assert candidates(StandInEmbedder(), "Anything?", []) == []
