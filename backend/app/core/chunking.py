"""Cut a clean document into passages.

A passage is a span of the clean text, so it can always be traced back to its page. It never crosses a heading, is
made of whole sentences unless one sentence alone is over the budget, and ends at a paragraph when that wastes less
than half of the budget. Neighbouring passages in a section share their boundary sentences, so that a fact and its
condition are not separated by a cut.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.core.cleaning import Block, CleanDocument
from app.core.sentences import split_sentences

MIN_BUDGET = 40


@dataclass(frozen=True, slots=True)
class Chunk:
    start: int
    end: int
    heading: str  # path of headings above it, "Leave › Annual leave"


@dataclass(frozen=True, slots=True)
class Section:
    heading: str
    level: int
    start: int  # of the heading, or of the first block when there is none
    end: int
    blocks: list[Block]


@dataclass(frozen=True, slots=True)
class _Unit:
    start: int
    end: int
    tokens: int
    starts_block: bool


def split_sections(document: CleanDocument) -> list[Section]:
    """Group blocks under their headings. A heading with nothing below it only appears in the paths of its children."""
    sections: list[Section] = []
    path: list[tuple[int, str]] = []
    heading: Block | None = None
    body: list[Block] = []

    def close() -> None:
        if body:
            first = heading or body[0]
            title = " › ".join(text for _, text in path)
            sections.append(Section(title, heading.level if heading else 0, first.start, body[-1].end, list(body)))

    for block in document.blocks:
        if block.kind != "heading":
            body.append(block)
            continue
        close()
        body.clear()
        heading = block
        path = [(level, text) for level, text in path if level < block.level]
        path.append((block.level, document.text[block.start : block.end]))
    close()
    if not sections and document.blocks:
        # Nothing but headings, for example a title page.
        sections.append(Section("", 0, document.blocks[0].start, document.blocks[-1].end, document.blocks))
    return sections


def chunk_document(
    document: CleanDocument, count_tokens: Callable[[str], int], budget: int, overlap: int
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in split_sections(document):
        # The heading is embedded together with the passage, so it uses part of the budget.
        room = max(MIN_BUDGET, budget - (count_tokens(section.heading) if section.heading else 0))
        units = [unit for block in section.blocks for unit in _units(document.text, block, count_tokens, room)]
        chunks.extend(Chunk(start, end, section.heading) for start, end in _pack(units, room, min(overlap, room // 2)))
    return chunks


def _units(text: str, block: Block, count_tokens: Callable[[str], int], room: int) -> list[_Unit]:
    units: list[_Unit] = []
    for start, end in split_sentences(text, block.start, block.end):
        tokens = count_tokens(text[start:end])
        pieces = [(start, end, tokens)] if tokens <= room else _split_long(text, start, end, count_tokens, room)
        units.extend(_Unit(a, b, n, starts_block=a == block.start) for a, b, n in pieces)
    return units


def _split_long(
    text: str, start: int, end: int, count_tokens: Callable[[str], int], room: int
) -> list[tuple[int, int, int]]:
    """Cut one oversized sentence between words. A single word over the budget is cut by characters."""
    pieces: list[tuple[int, int, int]] = []
    piece_start, piece_end, used = start, start, 0
    for word in re.compile(r"\S+").finditer(text, start, end):
        for a in range(word.start(), word.end(), room):
            b = min(a + room, word.end())
            tokens = count_tokens(text[a:b])
            if used and used + tokens > room:
                pieces.append((piece_start, piece_end, used))
                piece_start, used = a, 0
            piece_end = b
            used += tokens
    pieces.append((piece_start, piece_end, used))
    return pieces


def _pack(units: list[_Unit], room: int, overlap: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    first = 0
    while first < len(units):
        last = first
        used = 0
        while last < len(units) and (last == first or used + units[last].tokens <= room):
            used += units[last].tokens
            last += 1
        if last < len(units):
            last = _paragraph_end(units, first, last, room)
        spans.append((units[first].start, units[last - 1].end))
        if last == len(units):
            break
        following, shared = last, 0
        while following - 1 > first and shared + units[following - 1].tokens <= overlap:
            following -= 1
            shared += units[following].tokens
        first = following
    return spans


def _paragraph_end(units: list[_Unit], first: int, last: int, room: int) -> int:
    """Move the cut back to the end of a paragraph if the passage stays at least half full."""
    used = sum(unit.tokens for unit in units[first:last])
    for cut in range(last, first, -1):
        if used < room / 2:
            break
        if units[cut].starts_block:
            return cut
        used -= units[cut - 1].tokens
    return last
