"""Turn raw lines into one clean string without losing track of where each character came from.

What is repaired: headers and footers that repeat on most pages, words hyphenated at the end of a line, lines that
belong to one paragraph, ligatures and odd spaces. The result is a single string plus a source map with one number per
character: its index in the source page, or -1 for a character inserted here.
"""

import math
import re
from array import array
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from statistics import median
from typing import Literal

from app.core.ingestion import Line, RawDocument, RawPage

BlockKind = Literal["heading", "paragraph", "item", "row"]

INSERTED = -1
EDGE_LINES = 3
PART_CHARACTERS = 3000

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
INVISIBLE = dict.fromkeys("\u00ad\u200b\u200c\u200d\u2060\ufeff", "")

BULLET = re.compile(r"^[•◦▪‣·●○■*]\s+|^\(?(\d{1,2}|[a-zA-Z])[.)]\s+\S")
DASH_BULLET = re.compile(r"^[-–—]\s+\S")
NUMBERED_HEADING = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+[^\W\d_]")
PAGE_NUMBER = re.compile(r"^[-–—]?\s*(?:page\s+)?(\d{1,4})(?:\s*(?:/|of)\s*\d{1,4})?\s*[-–—]?$", re.IGNORECASE)
WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
SENTENCE_END = re.compile(r"[.!?:;][\"'”’)\]]*$")


@dataclass(frozen=True, slots=True)
class PageSpan:
    number: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Block:
    start: int
    end: int
    kind: BlockKind
    level: int = 0  # headings only; 1 is the highest


@dataclass(frozen=True, slots=True)
class CleanDocument:
    text: str
    pages: list[PageSpan]
    blocks: list[Block]
    source: array[int]
    page_kind: Literal["page", "part"]


def page_at(pages: list[PageSpan], offset: int) -> int:
    """The page number that holds a character of the clean text."""
    return pages[max(0, bisect_right([page.start for page in pages], offset) - 1)].number


def clean_document(document: RawDocument) -> CleanDocument:
    is_pdf = document.kind == "pdf"
    bodies = _without_margins(document.pages, is_pdf)
    pages = [RawPage(page.number, body) for page, body in zip(document.pages, bodies, strict=True)]
    paragraphs = list(_pdf_paragraphs(pages) if is_pdf else _text_paragraphs(pages))
    clean = _assemble(paragraphs, [page.number for page in pages], _vocabulary(pages))
    if document.kind == "txt" and len(pages) == 1:
        return CleanDocument(clean.text, _parts(clean), clean.blocks, clean.source, "part")
    return clean


# --- Repeated headers and footers --------------------------------------------------------------------------------


def _signature(line: Line, is_pdf: bool) -> tuple[int, str]:
    """What must match for two margin lines to count as the same. Page numbers may differ."""
    return round(line.baseline) if is_pdf else 0, re.sub(r"\d+", "#", " ".join(line.text.lower().split()))


def _without_margins(pages: list[RawPage], is_pdf: bool) -> list[list[Line]]:
    """Drop lines that repeat at the same edge of at least half of the pages.

    In a PDF they must also sit at the same height, which makes two pages enough evidence. A text file has no
    heights, so three pages are needed. A line is dropped only when every line between it and the edge is dropped too,
    so repeated text inside the body survives.

    The outermost line of a PDF page also goes when it is nothing but the number of that page. This is the only evidence
    there can be in a document of one page.
    """
    edges: list[tuple[list[Line], list[Line]]] = []
    for page in pages:
        ordered = sorted((line for line in page.lines if line.text), key=lambda line: -line.baseline)
        edges.append((ordered[:EDGE_LINES], ordered[::-1][:EDGE_LINES]))
    needed = max(2 if is_pdf else 3, math.ceil(len(pages) / 2))
    repeated = []
    for side in (0, 1):
        counts = Counter(s for edge in edges for s in {_signature(line, is_pdf) for line in edge[side]})
        repeated.append({signature for signature, count in counts.items() if count >= needed})
    kept: list[list[Line]] = []
    for page, edge in zip(pages, edges, strict=True):
        dropped: set[int] = set()
        for side in (0, 1):
            for position, line in enumerate(edge[side]):
                number = PAGE_NUMBER.match(line.text) if is_pdf and position == 0 and len(edge[side]) > 1 else None
                is_page_number = number is not None and int(number[1]) == page.number
                if _signature(line, is_pdf) not in repeated[side] and not is_page_number:
                    break
                dropped.add(line.start)
        kept.append([line for line in page.lines if not line.text or line.start not in dropped])
    return kept


# --- Paragraphs --------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Paragraph:
    kind: BlockKind
    lines: list[tuple[int, Line]]  # page number and line
    level: int = 0


def _pdf_paragraphs(pages: list[RawPage]) -> Iterator[_Paragraph]:
    lines = [(page.number, line) for page in pages for line in page.lines]
    if not lines:
        return
    sizes: Counter[float] = Counter()
    for _, line in lines:
        sizes[line.size] += len(line.text)
    body_size = sizes.most_common(1)[0][0]

    def is_heading(line: Line) -> bool:
        if len(line.text) > 150 or not any(ch.isalpha() for ch in line.text):
            return False
        return line.size >= body_size * 1.12 or (
            line.bold and line.size >= body_size * 0.98 and not line.text.endswith((".", ","))
        )

    styles = sorted({(line.size, line.bold) for _, line in lines if is_heading(line)}, reverse=True)
    distances = [
        (a.baseline - b.baseline) / a.size
        for (page_a, a), (page_b, b) in pairwise(lines)
        if page_a == page_b and a.size == b.size == body_size and 0 < a.baseline - b.baseline < 3 * a.size
    ]
    leading = median(distances) if distances else 1.2

    current: _Paragraph | None = None
    for page_number, line in lines:
        heading = is_heading(line)
        kind: BlockKind = "heading" if heading else "paragraph"
        previous_page, previous = current.lines[-1] if current else (0, line)
        if not heading and _starts_item(line.text, previous.text if current else ""):
            kind = "item"
        if (
            current
            and kind != "item"
            and _continues(current, previous_page, previous, page_number, line, heading, leading)
        ):
            current.lines.append((page_number, line))
            continue
        if current:
            yield current
        current = _Paragraph(kind, [(page_number, line)], styles.index((line.size, line.bold)) + 1 if heading else 0)
    if current:
        yield current


def _continues(
    current: _Paragraph, previous_page: int, previous: Line, page_number: int, line: Line, heading: bool, leading: float
) -> bool:
    if heading != (current.kind == "heading"):
        return False
    if heading and (line.size, line.bold) != (previous.size, previous.bold):
        return False
    if abs(line.size - previous.size) > 0.05 * previous.size:
        return False
    if page_number != previous_page:
        # A sentence that runs over the page break.
        return not heading and (
            previous.hyphen_break or (not SENTENCE_END.search(previous.text) and line.text[:1].islower())
        )
    distance = (previous.baseline - line.baseline) / previous.size
    if distance == 0:
        return True
    if not 0 < distance <= leading * 1.25:
        return False
    indented = line.left > previous.left + 0.8 * line.size
    return not (indented and current.kind == "paragraph" and SENTENCE_END.search(previous.text))


def _starts_item(text: str, previous: str) -> bool:
    if BULLET.match(text):
        return True
    # A dash can also be punctuation that happened to land at the start of a wrapped line.
    return bool(DASH_BULLET.match(text)) and (
        not previous or bool(SENTENCE_END.search(previous) or DASH_BULLET.match(previous))
    )


def _text_paragraphs(pages: list[RawPage]) -> Iterator[_Paragraph]:
    for page in pages:
        group: list[Line] = []
        for line in [*page.lines, Line("", 0, 0)]:
            if line.text:
                group.append(line)
            elif group:
                yield from _text_group(page.number, group)
                group = []


def _text_group(page: int, group: list[Line]) -> Iterator[_Paragraph]:
    """Lines between two blank lines: a heading, list, table rows or paragraph, or a heading right above one."""
    first = group[0].text
    level, rest = 0, group
    if len(group) > 1 and re.fullmatch(r"={3,}|-{3,}", group[1].text):
        level, rest = (1 if group[1].text[0] == "=" else 2), group[2:]
    elif match := re.match(r"(#{1,6})\s+\S", first):
        level, rest = len(match[1]), group[1:]
        group = [_trimmed(group[0], len(match[1])), *rest]
    elif len(group) == 1 and _looks_like_heading(first):
        numbered = NUMBERED_HEADING.match(first)
        level, rest = (numbered[1].count(".") + 2 if numbered else 2), []
    if level:
        yield _Paragraph("heading", [(page, group[0])], level)
    current: _Paragraph | None = None
    for line in rest:
        kind: BlockKind = "paragraph"
        if BULLET.match(line.text) or DASH_BULLET.match(line.text):
            kind = "item"
        elif re.search(r"\S(\t|\s{3,}|\s*\|\s*)\S", line.text):
            kind = "row"
        if current and kind == "paragraph" and current.kind != "row":
            current.lines.append((page, line))
            continue
        if current:
            yield current
        current = _Paragraph(kind, [(page, line)])
    if current:
        yield current


def _looks_like_heading(text: str) -> bool:
    if len(text) > 90 or text.endswith((".", ",", ";", ":", "?", "!")):
        return False
    letters = [ch for ch in text if ch.isalpha()]
    capitals = len(letters) >= 3 and all(ch.isupper() for ch in letters)
    return bool(NUMBERED_HEADING.match(text)) or capitals


def _trimmed(line: Line, count: int) -> Line:
    rest = line.text[count:]
    text = rest.lstrip()
    return Line(text, line.start + count + len(rest) - len(text), line.baseline, line.left)


# --- One string --------------------------------------------------------------------------------------------------


def _vocabulary(pages: list[RawPage]) -> set[str]:
    return {word.lower() for page in pages for line in page.lines for word in WORD.findall(line.text)}


def _keeps_hyphen(before: str, after: str, vocabulary: set[str]) -> bool:
    """Decide whether a hyphen at a line end belongs to the word ("well-known") or only to the line ("infor-mation").

    The rest of the document is the evidence: whichever spelling it uses elsewhere wins.
    """
    left = re.search(r"[^\W_]+(?:-[^\W_]+)*$", before)
    right = re.match(r"[^\W_]+", after)
    if not left or not right:
        return True
    if not (left[0][-1].isalpha() and right[0][0].islower()):
        return True  # "COVID-19", "Q3-Q4", "Anglo-Saxon"
    if f"{left[0]}-{right[0]}".lower() in vocabulary:
        return True
    return "-" in left[0] and f"{left[0]}{right[0]}".lower() not in vocabulary


class _Builder:
    def __init__(self) -> None:
        self.characters: list[str] = []
        self.source: array[int] = array("i")

    def __len__(self) -> int:
        return len(self.characters)

    def insert(self, text: str) -> None:
        self.characters.extend(text)
        self.source.extend([INSERTED] * len(text))

    def add(self, line: Line, start: int = 0, end: int | None = None) -> None:
        for index in range(start, len(line.text) if end is None else end):
            character = line.text[index]
            if character in INVISIBLE:
                continue
            if character.isspace() or not character.isprintable():
                if self.characters and self.characters[-1] not in " \n":
                    self._put(" ", line.start + index)
                continue
            for piece in LIGATURES.get(character, character):
                self._put(piece, line.start + index)

    def _put(self, character: str, source: int) -> None:
        self.characters.append(character)
        self.source.append(source)


def _assemble(paragraphs: list[_Paragraph], page_numbers: list[int], vocabulary: set[str]) -> CleanDocument:
    built = _Builder()
    blocks: list[Block] = []
    page_starts: dict[int, int] = {}
    previous_kind: BlockKind | None = None
    for paragraph in paragraphs:
        if previous_kind:
            together = paragraph.kind == previous_kind and paragraph.kind in ("item", "row")
            built.insert("\n" if together else "\n\n")
        block_start = len(built)
        for position, (page, line) in enumerate(paragraph.lines):
            following = paragraph.lines[position + 1][1].text if position + 1 < len(paragraph.lines) else ""
            page_starts.setdefault(page, len(built))
            if line.hyphen_break and following:
                built.add(line)
                if _keeps_hyphen(line.text, following, vocabulary):
                    built.insert("-")
            elif following and re.search(r"\w-$", line.text):
                keep = _keeps_hyphen(line.text[:-1], following, vocabulary)
                built.add(line, end=None if keep else len(line.text) - 1)
            else:
                built.add(line)
                if line.hyphen_break:
                    built.insert("-")
                if following and built.characters[-1] != " ":
                    built.insert(" ")
        blocks.append(Block(block_start, len(built), paragraph.kind, paragraph.level))
        previous_kind = paragraph.kind
    # Going backwards gives a page without text the start of the page after it, so its span is empty.
    pages: list[PageSpan] = []
    end = len(built)
    for number in reversed(page_numbers):
        start = page_starts.get(number, end)
        pages.append(PageSpan(number, start, end))
        end = start
    return CleanDocument("".join(built.characters), pages[::-1], blocks, built.source, "page")


def _parts(clean: CleanDocument) -> list[PageSpan]:
    """A text file has no pages, so it is divided into parts of a readable length, at a heading where possible."""
    starts = [0]
    for block in clean.blocks:
        length = block.start - starts[-1]
        if length >= PART_CHARACTERS or (block.kind == "heading" and length >= PART_CHARACTERS * 2 // 3):
            starts.append(block.start)
    ends = [*starts[1:], len(clean.text)]
    return [PageSpan(number, start, end) for number, (start, end) in enumerate(zip(starts, ends, strict=True), 1)]
