"""Checks that need the real embedding model: `uv run pytest -m model`, after `python -m scripts.download_model`."""

import json
from collections.abc import Iterator

import numpy as np
import pytest
from sqlalchemy import select

from app.config import Settings
from app.core.embedding import OnnxEmbedder, passage_text
from app.core.extracts import candidates
from app.database import Chunk, Document
from evaluation.bench import Bench, open_bench, read_questions
from evaluation.run import RESULTS, score

pytestmark = pytest.mark.model


@pytest.fixture(scope="module")
def embedder() -> OnnxEmbedder:
    return OnnxEmbedder(Settings().model_dir)


@pytest.fixture(scope="module")
def bench(embedder: OnnxEmbedder) -> Iterator[Bench]:
    with open_bench(embedder) as opened:
        yield opened


def test_vectors_have_length_one_and_the_stated_size(embedder: OnnxEmbedder) -> None:
    vectors = embedder.embed_passages(["A ferry.", "Tide gauges measure the level of the water in a harbour."])
    assert vectors.shape == (2, 384)
    assert np.linalg.norm(vectors, axis=1) == pytest.approx([1, 1], abs=1e-5)


def test_company_in_a_batch_hardly_changes_a_vector(embedder: OnnxEmbedder) -> None:
    """Padding is masked. The weights are 8-bit numbers scaled for each batch, so a small difference remains."""
    short, long = "A ferry.", "The gauge sends a reading every minute. " * 20
    alone = embedder.embed_passages([short])[0]
    assert float(alone @ embedder.embed_passages([short, long])[0]) > 0.99


def test_other_words_with_the_same_meaning_are_closer(embedder: OnnxEmbedder) -> None:
    query = embedder.embed_query("How much holiday do I get?")
    leave, lunch = embedder.embed_passages(["Every employee has 27 days of annual leave.", "Lunch is served at noon."])
    assert query @ leave > query @ lunch + 0.1


def test_no_passage_is_cut_by_the_model(bench: Bench, embedder: OnnxEmbedder) -> None:
    with bench.database.session() as session:
        rows = session.execute(select(Document.title, Chunk.heading, Chunk.text).join(Chunk.document)).all()
    longest = max(embedder.count_tokens(passage_text(*row)) for row in rows)
    assert longest + 2 <= embedder.max_tokens  # two special tokens


def test_the_example_question_of_the_page_gets_its_answer(bench: Bench, embedder: OnnxEmbedder) -> None:
    """The sentence that answers it never says "leave"; only the headings above it do."""
    question = "How many days of leave can be carried over?"
    first = bench.search.find(question, "hybrid", 1, None)[0]
    [found] = candidates(embedder, question, [(first.document.title, first.chunk.heading, first.chunk.text)])
    start, end = found.best
    assert first.chunk.text[start:end].startswith("Up to six unused days may be carried into the next year")


def test_the_published_retrieval_results_can_be_repeated(bench: Bench) -> None:
    """The tolerance is for other processors, which round the 8-bit model differently: one question is 0.028."""
    published = json.loads(RESULTS.read_text(encoding="utf-8"))["retrieval"]["overall"]
    scores = score(bench, [question for question in read_questions("report") if question.answerable])
    for mode, measures in published.items():
        for measure, value in measures.items():
            assert np.mean(scores[mode][measure]) == pytest.approx(value, abs=0.03), f"{mode} {measure}"
