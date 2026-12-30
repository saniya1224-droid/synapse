"""Split a span of text into sentences, as offsets."""

import re

BOUNDARY = re.compile(r"[.!?][\"'”’)\]]*\s+(?=[\"'“‘(\[]?[^\W_])")
ABBREVIATIONS = {
    "e.g", "i.e", "etc", "vs", "cf", "approx", "no", "nos", "fig", "figs", "sec", "ch", "vol", "pp", "dr", "mr", "mrs",
    "ms", "prof", "st", "inc", "ltd", "co", "corp", "dept", "est", "jr", "sr", "a.m", "p.m", "u.s", "u.k",
}  # fmt: skip


def split_sentences(text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    sentence_start = start
    for match in BOUNDARY.finditer(text, start, end):
        if _is_boundary(text, match, sentence_start, end):
            spans.append((sentence_start, _trim_right(text, sentence_start, match.end())))
            sentence_start = match.end()
    last = _trim_right(text, sentence_start, end)
    if last > sentence_start:
        spans.append((sentence_start, last))
    return spans


def _is_boundary(text: str, match: re.Match[str], sentence_start: int, end: int) -> bool:
    following = text[match.end() : min(match.end() + 2, end)].lstrip("\"'“‘([")
    if text[match.start()] != ".":
        return not following[:1].islower()
    if following[:1].islower():
        return False
    words = text[sentence_start : match.start()].split()
    word = words[-1].lstrip("\"'“‘([") if words else ""
    if len(word) == 1 and word.isalpha() and word.isupper():
        return False  # an initial, as in "J. Smith"
    if len(words) == 1 and re.fullmatch(r"\d{1,2}|[a-z]", word):
        return False  # a list number, as in "3. Lock the door"
    return word.lower() not in ABBREVIATIONS


def _trim_right(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1].isspace():
        end -= 1
    return end
