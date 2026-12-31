from pathlib import Path

import pytest

from app.config import Settings
from app.core.cleaning import INSERTED, LIGATURES, CleanDocument, clean_document, page_at
from app.core.ingestion import RawDocument, ReadLimits, read_document
from tests.helpers import pdf

LIMITS = ReadLimits(pages=50, characters=100_000, seconds=30)
SAMPLES = sorted(path for path in Settings().corpus_dir.iterdir() if path.suffix != ".json")


def read(data: bytes | str, name: str = "") -> tuple[RawDocument, CleanDocument]:
    if isinstance(data, str):
        raw = read_document(data.encode(), name or "a.txt", LIMITS)
    else:
        raw = read_document(data, name or "a.pdf", LIMITS)
    return raw, clean_document(raw)


def blocks(document: CleanDocument) -> list[tuple[str, str]]:
    return [(block.kind, document.text[block.start : block.end]) for block in document.blocks]


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.stem)
def test_every_character_traces_back_to_its_source(path: Path) -> None:
    """The promise that citations rest on, checked for every character of every sample file."""
    raw, clean = read(path.read_bytes(), path.name)
    assert len(clean.source) == len(clean.text)
    source = {
        page.number: {line.start + i: ch for line in page.lines for i, ch in enumerate(line.text)} for page in raw.pages
    }
    inserted = 0
    for offset, (character, index) in enumerate(zip(clean.text, clean.source, strict=True)):
        if index == INSERTED:
            inserted += 1
            assert character in " \n-"
            continue
        page = 1 if clean.page_kind == "part" else page_at(clean.pages, offset)
        original = source[page][index]
        assert character == original or (character == " " and original.isspace()) or character in LIGATURES[original]
    assert inserted < len(clean.text) / 10


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.stem)
def test_pages_and_blocks_cover_the_text_in_order(path: Path) -> None:
    _, clean = read(path.read_bytes(), path.name)
    assert clean.pages[0].start == 0
    assert clean.pages[-1].end == len(clean.text)
    assert all(a.end == b.start for a, b in zip(clean.pages, clean.pages[1:], strict=False))
    assert all(a.end < b.start for a, b in zip(clean.blocks, clean.blocks[1:], strict=False))


def hyphenated(first: str, second: str, *elsewhere: str) -> str:
    lines = [(700.0 - 13 * i, text) for i, text in enumerate([first, second, *elsewhere])]
    return read(pdf(lines))[1].text


def test_a_word_split_at_the_line_end_is_joined() -> None:
    text = hyphenated("The technician starts the exami-", "nation of the housing after lunch.")
    assert "the examination of the housing" in text


def test_a_real_hyphen_is_kept_when_the_document_uses_it() -> None:
    text = hyphenated("This is a well-", "known fault in the field.", "A well-known fault is easy to repair.")
    assert text.count("well-known") == 2


def test_a_hyphen_before_a_number_or_capital_is_kept() -> None:
    assert "part TG-400 is" in hyphenated("The housing of part TG-", "400 is made of metal and glass.")
    assert "the Anglo-Saxon coast" in hyphenated("They sailed along the Anglo-", "Saxon coast for many days.")


def test_hyphens_in_text_files() -> None:
    _, clean = read("The technician starts the exami-\nnation of the housing after lunch.")
    assert clean.text == "The technician starts the examination of the housing after lunch."


def paged(count: int, **extra: str) -> bytes:
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    pages = []
    for number in range(count):
        page = [(800.0, "Tarnholt Instruments"), (30.0, f"Page {number + 1} of {count}")]
        page += [(700.0 - 13 * i, f"Body text {words[number]} line {words[i]} here.") for i in range(5)]
        if "body" in extra:
            page += [(620.0, extra["body"]), (600.0, f"The last line is {words[number]}.")]
        pages.append(page)
    return pdf(*pages)


@pytest.mark.parametrize("count", [2, 3, 6])
def test_repeated_headers_and_footers_go(count: int) -> None:
    text = read(paged(count))[1].text
    assert "Tarnholt" not in text
    assert "Page" not in text
    assert text.count("Body text") == 5 * count


def test_one_page_gives_no_evidence_of_a_header() -> None:
    text = read(paged(1))[1].text
    assert "Tarnholt Instruments" in text
    assert "Page 1" not in text  # but this can only be the number of the page


@pytest.mark.parametrize(
    ("last", "stays"),
    [("1", False), ("- 1 -", False), ("Page 1/3", False), ("2", True), ("1 kg", True), ("Pages 1", True), ("1.", True)],
)
def test_only_the_number_of_this_page_goes(last: str, stays: bool) -> None:
    page = [(700.0, "The gauge weighs less than two bags of sugar."), (30.0, last)]
    assert (last in read(pdf(page))[1].text) is stays


def test_a_sentence_repeated_in_the_body_stays() -> None:
    text = read(paged(4, body="Always wear a life jacket."))[1].text
    assert text.count("Always wear a life jacket.") == 4


def test_a_sentence_over_a_page_break_is_one_paragraph() -> None:
    _, clean = read(pdf([(100, "The lead posts an update every")], [(700, "thirty minutes until it is over.")]))
    assert blocks(clean) == [("paragraph", "The lead posts an update every thirty minutes until it is over.")]
    second = clean.text.index("thirty")
    assert page_at(clean.pages, second - 2) == 1
    assert page_at(clean.pages, second) == 2


def test_paragraphs_headings_and_lists_in_a_pdf() -> None:
    lines = [
        (760.0, "Leave", "Helvetica-Bold", 18.0),
        (730.0, "Annual leave", "Helvetica-Bold", 13.0),
        (710.0, "Every employee has 27 days of leave.", "Helvetica", 11.0),
        (697.0, "Ask for it four weeks ahead.", "Helvetica", 11.0),
        (675.0, "A new paragraph follows a wider gap.", "Helvetica", 11.0),
        (662.0, "It has two lines, like the first.", "Helvetica", 11.0),
        (640.0, "• First item", "Helvetica", 11.0),
        (627.0, "• Second item", "Helvetica", 11.0),
    ]
    _, clean = read(pdf(lines))
    assert blocks(clean) == [
        ("heading", "Leave"),
        ("heading", "Annual leave"),
        ("paragraph", "Every employee has 27 days of leave. Ask for it four weeks ahead."),
        ("paragraph", "A new paragraph follows a wider gap. It has two lines, like the first."),
        ("item", "• First item"),
        ("item", "• Second item"),
    ]
    assert [block.level for block in clean.blocks[:2]] == [1, 2]


def test_structure_of_a_text_file() -> None:
    text = (
        "User guide\n==========\n\n## Setup\n\nPlug it in\nand wait.\n\n3.1 First start\n\nThe lamp is green.\n\n"
        "SAFETY\n\n1. Stop the pump.\n2. Close the valve.\n\nVolts   Amps\n12      2\n"
    )
    _, clean = read(text)
    assert blocks(clean) == [
        ("heading", "User guide"),
        ("heading", "Setup"),
        ("paragraph", "Plug it in and wait."),
        ("heading", "3.1 First start"),
        ("paragraph", "The lamp is green."),
        ("heading", "SAFETY"),
        ("item", "1. Stop the pump."),
        ("item", "2. Close the valve."),
        ("row", "Volts Amps"),
        ("row", "12 2"),
    ]
    assert [block.level for block in clean.blocks if block.kind == "heading"] == [1, 2, 3, 2]


def test_ligatures_and_invisible_characters() -> None:
    _, clean = read("The ﬁrst oﬃce\u00a0has a soft\u00adware  shelf.")
    assert clean.text == "The first office has a software shelf."
    assert clean.source[4] == clean.source[5]  # "f" and "i" come from the same character


def test_a_long_text_file_is_divided_into_parts() -> None:
    paragraph = "This sentence is here to make the file long enough. " * 12
    _, clean = read("\n\n".join([paragraph] * 12))
    assert clean.page_kind == "part"
    assert len(clean.pages) == 3
    starts = {block.start for block in clean.blocks}
    assert all(page.start in starts for page in clean.pages)


def test_a_text_file_with_form_feeds_has_pages() -> None:
    _, clean = read("The first page has these words.\fThe second page has these words.")
    assert clean.page_kind == "page"
    assert page_at(clean.pages, clean.text.index("second")) == 2
