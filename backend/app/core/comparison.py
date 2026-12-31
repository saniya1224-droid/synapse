"""Compare two documents: pair their sections, then the sentences inside each pair.

No language model is involved. Everything in the result is a span of one of the documents.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Literal

import numpy as np

from app.core.chunking import Section
from app.core.embedding import Vectors

# "1,250.50", "don't" and "TG-400" are one word each; the full stop after a word is not part of it.
WORD_OR_SIGN = re.compile(r"\w+(?:[-'’.,:/]\w+)*|[^\w\s]")

SECTION_SIMILARITY = 0.72
SENTENCE_SIMILARITY = 0.78
SAME_HEADING_BONUS = 0.15

Span = tuple[int, int]
ChangeKind = Literal["same", "changed", "removed", "added"]


@dataclass(frozen=True, slots=True)
class Side:
    text: str
    sections: list[Section]
    vectors: Vectors  # one row per section
    sentences: list[list[Span]]  # the sentences of each section


@dataclass(frozen=True, slots=True)
class Change:
    kind: ChangeKind
    left: Span | None
    right: Span | None
    # The words that differ, as spans of the document text.
    left_marks: list[Span] = field(default_factory=list)
    right_marks: list[Span] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SectionPair:
    left: int | None
    right: int | None
    similarity: float | None
    changes: list[Change]


def compare(left: Side, right: Side, embed: Callable[[Sequence[str]], Vectors]) -> list[SectionPair]:
    pairs = _best_pairs(_section_scores(left, right), SECTION_SIMILARITY)
    cosine = left.vectors @ right.vectors.T
    partner = dict(pairs)
    result = [
        SectionPair(
            i,
            partner.get(i),
            float(cosine[i, partner[i]]) if i in partner else None,
            _compare_sentences(
                left.text, left.sentences[i], right.text, right.sentences[partner[i]] if i in partner else [], embed
            ),
        )
        for i in range(len(left.sections))
    ]
    # Sections that exist only on the right are shown after the section they follow in their own document.
    paired = {j: i for i, j in pairs}
    for j in range(len(right.sections)):
        if j not in paired:
            before = next((at for at, pair in enumerate(result) if j > 0 and pair.right == j - 1), -1)
            changes = _compare_sentences(left.text, [], right.text, right.sentences[j], embed)
            result.insert(before + 1, SectionPair(None, j, None, changes))
    return result


def _section_scores(left: Side, right: Side) -> Vectors:
    scores: Vectors = left.vectors @ right.vectors.T
    for i, a in enumerate(left.sections):
        for j, b in enumerate(right.sections):
            name = _last_heading(a)
            if name and name == _last_heading(b):
                scores[i, j] += SAME_HEADING_BONUS
    return scores


def _last_heading(section: Section) -> str:
    # Without its number, because inserting a section renumbers the ones after it.
    return re.sub(r"^[\d.]+\s+", "", section.heading.split(" › ")[-1]).casefold()


def _best_pairs(scores: Vectors, minimum: float) -> list[tuple[int, int]]:
    """Take the best remaining pair until none is good enough. Each row and column is used once."""
    pairs: list[tuple[int, int]] = []
    open_scores = scores.copy()
    while open_scores.size:
        i, j = divmod(int(open_scores.argmax()), open_scores.shape[1])
        if open_scores[i, j] < minimum:
            break
        pairs.append((i, j))
        open_scores[i, :] = -np.inf
        open_scores[:, j] = -np.inf
    return pairs


def _compare_sentences(
    left_text: str,
    left: Sequence[Span],
    right_text: str,
    right: Sequence[Span],
    embed: Callable[[Sequence[str]], Vectors],
) -> list[Change]:
    """Equal sentences are found by their text. Only the others are embedded, to find rewordings."""
    waiting: defaultdict[str, list[int]] = defaultdict(list)
    for j, (start, end) in enumerate(right):
        waiting[_plain(right_text[start:end])].append(j)
    partner: dict[int, int] = {}
    equal: set[int] = set()
    for i, (start, end) in enumerate(left):
        if waiting[_plain(left_text[start:end])]:
            partner[i] = waiting[_plain(left_text[start:end])].pop(0)
            equal.add(i)
    rest_left = [i for i in range(len(left)) if i not in partner]
    rest_right = [j for j in range(len(right)) if j not in partner.values()]
    if rest_left and rest_right:
        vectors = embed(
            [left_text[slice(*left[i])] for i in rest_left] + [right_text[slice(*right[j])] for j in rest_right]
        )
        scores = vectors[: len(rest_left)] @ vectors[len(rest_left) :].T
        partner.update({rest_left[i]: rest_right[j] for i, j in _best_pairs(scores, SENTENCE_SIMILARITY)})

    changes: list[Change] = []
    for i, span in enumerate(left):
        if i in equal:
            changes.append(Change("same", span, right[partner[i]]))
        elif i in partner:
            other = right[partner[i]]
            changes.append(Change("changed", span, other, *_different_words(left_text, span, right_text, other)))
        else:
            changes.append(Change("removed", span, None))
    for j, span in enumerate(right):
        if j not in partner.values():
            before = next((at for at, change in enumerate(changes) if j > 0 and change.right == right[j - 1]), -1)
            # At the start of a section, a new sentence follows the ones it replaced.
            while before + 1 < len(changes) and changes[before + 1].kind == "removed":
                before += 1
            changes.insert(before + 1, Change("added", None, span))
    return changes


def _plain(sentence: str) -> str:
    return " ".join(sentence.casefold().split())


def _different_words(left_text: str, left: Span, right_text: str, right: Span) -> tuple[list[Span], list[Span]]:
    a = [(m.start(), m.end()) for m in WORD_OR_SIGN.finditer(left_text, *left)]
    b = [(m.start(), m.end()) for m in WORD_OR_SIGN.finditer(right_text, *right)]
    matcher = SequenceMatcher(None, [left_text[s:e] for s, e in a], [right_text[s:e] for s, e in b], autojunk=False)
    left_marks, right_marks = [], []
    for operation, a1, a2, b1, b2 in matcher.get_opcodes():
        if operation != "equal":
            if a2 > a1:
                left_marks.append((a[a1][0], a[a2 - 1][1]))
            if b2 > b1:
                right_marks.append((b[b1][0], b[b2 - 1][1]))
    return left_marks, right_marks
