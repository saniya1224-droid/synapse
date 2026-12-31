"""Fusion, vector search, keyword queries and the measures, against results worked out by hand."""

import sqlite3

import numpy as np
import pytest

from app.core.embedding import normalised
from app.core.fusion import reciprocal_rank_fusion
from app.core.keywords import codes, match_expression
from app.core.metrics import ndcg_at, recall_at, reciprocal_rank
from app.core.vectors import ModelMismatch, VectorIndex
from app.services.search import FUSION_DEPTH, FUSION_K


def test_fusion_by_hand() -> None:
    fused = reciprocal_rank_fusion({"keyword": [1, 2, 3], "semantic": [3, 1, 4]}, k=60)
    # 1: 1/61 + 1/62 = 0.032522   3: 1/63 + 1/61 = 0.032266   2: 1/62 = 0.016129   4: 1/63 = 0.015873
    assert [item.item for item in fused] == [1, 3, 2, 4]
    assert [round(item.score, 6) for item in fused] == [0.032522, 0.032266, 0.016129, 0.015873]
    assert {name: vote.rank for name, vote in fused[1].votes.items()} == {"keyword": 3, "semantic": 1}


def test_first_in_one_list_beats_last_in_both() -> None:
    """The reason for the chosen k. With the paper's 60 and short lists, the opposite happens."""
    last = FUSION_DEPTH - 1
    keyword = [100 + i for i in range(last)] + [1]
    semantic = [2] + [200 + i for i in range(last - 1)] + [1]
    ranks = {
        k: [item.item for item in reciprocal_rank_fusion({"k": keyword, "s": semantic}, k)] for k in (FUSION_K, 60)
    }
    assert ranks[FUSION_K].index(2) < ranks[FUSION_K].index(1)
    assert ranks[60].index(1) < ranks[60].index(2)


def test_fusion_of_nothing() -> None:
    assert reciprocal_rank_fusion({"keyword": [], "semantic": []}, 5) == []


def test_vector_search_equals_a_plain_loop() -> None:
    rng = np.random.default_rng(7)
    index = VectorIndex("m", 16)
    rows = {}
    for document in range(5):
        vectors = normalised(rng.normal(size=(20, 16)).astype(np.float32))
        ids = [document * 20 + i for i in range(20)]
        index.put("m", document, ids, vectors)
        rows.update({i: (document, v) for i, v in zip(ids, vectors, strict=True)})
    query = normalised(rng.normal(size=16).astype(np.float32))
    for allowed in (None, [1, 3]):
        plain = sorted(
            (
                (sum(float(a) * float(b) for a, b in zip(v, query, strict=True)), i)
                for i, (d, v) in rows.items()
                if allowed is None or d in allowed
            ),
            reverse=True,
        )[:7]
        found = index.search(query, 7, allowed)
        assert [i for i, _ in found] == [i for _, i in plain]
        assert [s for _, s in found] == pytest.approx([s for s, _ in plain], abs=1e-5)


def test_vectors_of_different_models_are_never_mixed() -> None:
    index = VectorIndex("model-a", 4)
    with pytest.raises(ModelMismatch):
        index.put("model-b", 1, [1], np.ones((1, 4), dtype=np.float32))  # same size, other model
    with pytest.raises(ModelMismatch):
        index.put("model-a", 1, [1], np.ones((1, 5), dtype=np.float32))
    with pytest.raises(ModelMismatch):
        index.search(np.ones(5, dtype=np.float32), 1)
    assert len(index) == 0


def test_putting_a_document_again_replaces_it() -> None:
    index = VectorIndex("m", 2)
    index.put("m", 1, [1, 2], np.array([[1, 0], [0, 1]], dtype=np.float32))
    index.put("m", 2, [3], np.array([[1, 0]], dtype=np.float32))
    index.put("m", 1, [4], np.array([[0, 1]], dtype=np.float32))
    assert [i for i, _ in index.search(np.array([1, 0], dtype=np.float32), 10)] == [3, 4]
    index.remove_document(1)
    assert len(index) == 1
    assert index.search(np.array([1, 0], dtype=np.float32), 10, []) == []


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("How many days of annual leave?", '"many" OR "days" OR "annual" OR "leave"'),
        ("fault E-417", '"fault" OR "E 417"'),
        ("What does E-502 mean?", '"E 502"'),
        ('"annual leave" policy', '"annual leave" OR "policy"'),
        ("who are you", '"who" OR "are" OR "you"'),  # nothing but common words, so they are used after all
        ("?? !! --", None),
        ("", None),
    ],
)
def test_keyword_query(query: str, expected: str | None) -> None:
    assert match_expression(query) == expected


@pytest.mark.parametrize(
    "query", ['a" OR "b', "NEAR(a b)", "text:secret", "a* AND NOT b", '"""', "(((", "'; DROP TABLE x"]
)
def test_no_input_can_break_the_query_language(query: str) -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE VIRTUAL TABLE t USING fts5(heading, text)")
    expression = match_expression(query)
    if expression:
        connection.execute("SELECT * FROM t WHERE t MATCH ?", (expression,)).fetchall()
    connection.close()


def test_codes() -> None:
    assert codes("What is E-502 on a TG-400 since 2024, and SH40?") == ["E-502", "TG-400", "SH40?"]
    assert codes("What happened in 1998") == []


def test_measures_by_hand() -> None:
    """Two evidence items. The first is found at rank 2, again at rank 3, and the second at rank 4."""
    hits = [frozenset[int](), frozenset({0}), frozenset({0}), frozenset({1})]
    assert recall_at(hits, 2, 1) == 0
    assert recall_at(hits, 2, 3) == 0.5
    assert recall_at(hits, 2, 5) == 1
    assert reciprocal_rank(hits) == 0.5
    # DCG = 1/log2(3) + 1/log2(5) = 0.63093 + 0.43068; ideal = 1 + 0.63093
    assert ndcg_at(hits, 2, 10) == pytest.approx(1.06161 / 1.63093, abs=1e-4)
    assert ndcg_at(hits, 2, 3) == pytest.approx(0.63093 / 1.63093, abs=1e-4)


def test_measures_at_the_ends() -> None:
    assert ndcg_at([frozenset({0, 1})], 2, 10) == 1.0  # one passage with everything is as good as it gets
    assert (recall_at([], 1, 5), reciprocal_rank([]), ndcg_at([], 1, 5)) == (0, 0, 0)
