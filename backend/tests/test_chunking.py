from pathlib import Path

import pytest

from app.core.chunking import MIN_BUDGET, chunk_document
from app.core.cleaning import CleanDocument, clean_document
from app.core.ingestion import ReadLimits, read_document
from app.core.sentences import split_sentences
from tests.helpers import StandInEmbedder
from tests.test_cleaning import SAMPLES

LIMITS = ReadLimits(pages=50, characters=1_000_000, seconds=30)
count = StandInEmbedder().count_tokens


def clean(text: str) -> CleanDocument:
    return clean_document(read_document(text.encode(), "a.txt", LIMITS))


def sentences(text: str) -> list[str]:
    return [text[a:b] for a, b in split_sentences(text, 0, len(text))]


def test_sentences() -> None:
    assert sentences("It works. Does it? Yes! “Good.” Then stop.") == [
        "It works.", "Does it?", "Yes!", "“Good.”", "Then stop.",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "The limit is 0.38 euros a kilometre in 2026.",
        "Ask Dr. Smith or J. Miller about it.",
        "Use a tool, e.g. Python, for this.",
        "See Fig. 3 and No. 7 for details.",
        "Call at 9 a.m. Monday if it rings.",
        "3. Lock the door behind you.",
        "Version 3.2 corrected an error.",
    ],
)
def test_a_full_stop_that_does_not_end_a_sentence(text: str) -> None:
    assert sentences(text) == [text]


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.stem)
@pytest.mark.parametrize(("budget", "overlap"), [(60, 15), (220, 40)])
def test_passages_of_the_sample_files(path: Path, budget: int, overlap: int) -> None:
    document = clean_document(read_document(path.read_bytes(), path.name, LIMITS))
    chunks = chunk_document(document, count, budget, overlap)
    headings = [block for block in document.blocks if block.kind == "heading"]
    covered: set[int] = set()
    for chunk in chunks:
        room = max(MIN_BUDGET, budget - count(chunk.heading))
        assert 0 < count(document.text[chunk.start : chunk.end]) <= room
        assert document.text[chunk.start : chunk.end].strip() == document.text[chunk.start : chunk.end]
        assert not any(chunk.start < heading.end and heading.start < chunk.end for heading in headings)
        covered.update(range(chunk.start, chunk.end))
    missed = [
        i for b in document.blocks if b.kind != "heading" for i in range(b.start, b.end)
        if i not in covered and not document.text[i].isspace()
    ]  # fmt: skip
    assert missed == []


def test_overlap_by_hand() -> None:
    """Six sentences of ten tokens, a budget of 40 and an overlap of 10: four fit, and the last is repeated."""
    words = "one two three four five six seven eight"
    document = clean(" ".join(f"S{i} {words}." for i in range(6)))
    chunks = chunk_document(document, count, budget=40, overlap=10)
    found = [
        [name for name in ("S0", "S1", "S2", "S3", "S4", "S5") if name in document.text[c.start : c.end]]
        for c in chunks
    ]
    assert found == [["S0", "S1", "S2", "S3"], ["S3", "S4", "S5"]]


def test_a_cut_prefers_the_end_of_a_paragraph() -> None:
    sentence = "one two three four five six seven eight nine."  # ten tokens
    document = clean(f"{sentence} {sentence} {sentence}\n\n{sentence} {sentence}")
    first, second = chunk_document(document, count, budget=40, overlap=0)
    assert document.text[first.start : first.end] == f"{sentence} {sentence} {sentence}"
    assert document.text[second.start : second.end] == f"{sentence} {sentence}"


def test_a_sentence_over_the_budget_is_cut_between_words() -> None:
    document = clean("word " * 199 + "end.")
    chunks = chunk_document(document, count, budget=50, overlap=0)
    assert [count(document.text[c.start : c.end]) for c in chunks] == [50, 50, 50, 49, 2]  # "end." is two
    assert " ".join(document.text[c.start : c.end] for c in chunks[:4]) == document.text[: chunks[3].end]


def test_one_endless_word_is_cut_too() -> None:
    document = clean("x" * 5000)
    chunks = chunk_document(document, lambda text: len(text), budget=50, overlap=10)
    assert all(c.end - c.start <= 50 for c in chunks)
    assert chunks[-1].end == 5000


def test_heading_paths() -> None:
    document = clean("# Leave\n\nIntro.\n\n## Annual\n\nText.\n\n## Sick\n\nMore.\n\n# Conduct\n\nRules.\n\n# Empty")
    assert [chunk.heading for chunk in chunk_document(document, count, 100, 0)] == [
        "Leave", "Leave › Annual", "Leave › Sick", "Conduct",
    ]  # fmt: skip


def test_a_document_of_headings_only_is_still_searchable() -> None:
    document = clean("# The title of this document\n\n# Another heading in it")
    (chunk,) = chunk_document(document, count, 100, 0)
    assert "Another heading" in document.text[chunk.start : chunk.end]
