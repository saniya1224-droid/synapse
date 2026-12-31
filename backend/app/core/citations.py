"""Check what the language model wrote against the passages it was given.

This proves that a source exists and says the quoted words. It does not prove that the statement follows from them; the
reader still has to judge that, which is why every note opens the page.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

MIN_QUOTE_WORDS = 3

REPLACEMENTS = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‑": "-", "−": "-", "…": "..."}
NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
} | {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90"}


@dataclass(frozen=True, slots=True)
class DraftCitation:
    passage: int
    quote: str


@dataclass(frozen=True, slots=True)
class DraftStatement:
    text: str
    citations: list[DraftCitation]


@dataclass(frozen=True, slots=True)
class Note:
    """A verified citation: the passage index (from 0) and where the quoted words are inside that passage."""

    passage: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Removed:
    statement: str
    quote: str
    reason: str


@dataclass(frozen=True, slots=True)
class CheckedStatement:
    text: str
    notes: list[int]  # numbers into CheckedAnswer.notes, from 1
    caution: str = ""


@dataclass(slots=True)
class CheckedAnswer:
    statements: list[CheckedStatement] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    removed: list[Removed] = field(default_factory=list)


def check_answer(
    draft: Sequence[DraftStatement], passages: Sequence[str], labels: Sequence[str] | None = None
) -> CheckedAnswer:
    """Keep the citations that hold. A statement left without any is moved to `removed` as a whole.

    A label is what the model was told about a passage, such as its title. A figure from there, like the year of a
    policy, is not a mistake. Quotations are only ever looked for in the passages themselves.
    """
    known = [f"{label} {passage}" for label, passage in zip(labels, passages, strict=True)] if labels else passages
    answer = CheckedAnswer()
    for statement in draft:
        text = " ".join(statement.text.split())
        if not text:
            continue
        if not statement.citations:
            answer.removed.append(Removed(text, "", "No source was given for this sentence."))
        numbers: list[int] = []
        for citation in statement.citations:
            found = _locate(citation, passages)
            if isinstance(found, str):
                answer.removed.append(Removed(text, citation.quote, found))
                continue
            if found not in answer.notes:
                answer.notes.append(found)
            number = answer.notes.index(found) + 1
            if number not in numbers:
                numbers.append(number)
        if numbers:
            cited = [known[answer.notes[number - 1].passage] for number in numbers]
            answer.statements.append(CheckedStatement(text, sorted(numbers), _number_caution(text, cited)))
    return answer


def _locate(citation: DraftCitation, passages: Sequence[str]) -> Note | str:
    if not 1 <= citation.passage <= len(passages):
        return f"Passage {citation.passage} was not among the {len(passages)} passages supplied."
    quote = citation.quote.strip()
    words = re.findall(r"\w+", quote)
    if len(words) < MIN_QUOTE_WORDS and not any(ch.isdigit() for ch in quote):
        return "The quotation is too short to show anything."
    span = find_quote(quote, passages[citation.passage - 1])
    if span is None:
        return f"The quoted words are not in passage {citation.passage}."
    return Note(citation.passage - 1, *span)


def find_quote(quote: str, passage: str) -> tuple[int, int] | None:
    """Where a quote is in a passage. Only case, spacing and the style of quotes and dashes may differ."""
    needle, _ = _folded(quote)
    needle = needle.strip(" \"'.,;:")
    if not needle:
        return None
    haystack, positions = _folded(passage)
    # Whole words only: "5 days" must not match inside "25 days".
    match = re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack)
    if not match:
        return None
    return positions[match.start()], positions[match.end() - 1] + 1


def _folded(text: str) -> tuple[str, list[int]]:
    """Text for comparison, with the original position of every character."""
    characters: list[str] = []
    positions: list[int] = []
    for index, character in enumerate(text):
        if character.isspace():
            if characters and characters[-1] == " ":
                continue
            replacement = " "
        else:
            replacement = REPLACEMENTS.get(character, character).casefold()
        characters.extend(replacement)
        positions.extend([index] * len(replacement))
    return "".join(characters), positions


def _figures(text: str) -> dict[str, str]:
    """Numbers without separators, and how each was written."""
    return {n.replace(",", ""): n.rstrip(",") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _numbers(text: str) -> set[str]:
    return set(_figures(text)) | {NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS}


def _number_caution(statement: str, passages: Sequence[str]) -> str:
    """A wrong figure is the most harmful small mistake, and one that can be checked without understanding the text."""
    known = set().union(*(_numbers(passage) for passage in passages))
    missing = sorted(written for number, written in _figures(statement).items() if number not in known)
    if not missing:
        return ""
    figures = "The figure" if len(missing) == 1 else "The figures"
    verb = "does" if len(missing) == 1 else "do"
    return f"{figures} {', '.join(missing)} {verb} not appear in the cited passage."
