"""Load two documents, compare them, and describe the result with places that can be opened."""

import numpy as np

from app.core.chunking import Section, split_sections
from app.core.cleaning import CleanDocument, page_at
from app.core.comparison import Side, Span, compare
from app.core.embedding import Vectors, normalised, passage_text
from app.core.sentences import split_sentences
from app.database import Document
from app.errors import AppError
from app.schemas import ChangeOut, Place, SectionPairOut, SentenceOut
from app.services.indexer import Indexer
from app.services.library import Library

MAX_SENTENCES = 600


class Comparer:
    def __init__(self, library: Library, indexer: Indexer) -> None:
        self._library = library
        self._indexer = indexer

    def compare(self, left_id: int, right_id: int) -> list[SectionPairOut]:
        if left_id == right_id:
            raise AppError(422, "same_document", "Choose two different documents.")
        documents = self._library.content(left_id), self._library.content(right_id)
        cleans = documents[0].clean(), documents[1].clean()
        left, right = (self._side(document, clean) for document, clean in zip(documents, cleans, strict=True))
        return [
            SectionPairOut(
                left=_heading(left.sections[pair.left], documents[0]) if pair.left is not None else None,
                right=_heading(right.sections[pair.right], documents[1]) if pair.right is not None else None,
                similarity=pair.similarity,
                changes=[
                    ChangeOut(
                        kind=change.kind,
                        left=_sentence(documents[0], cleans[0], left, pair.left, change.left, change.left_marks),
                        right=_sentence(documents[1], cleans[1], right, pair.right, change.right, change.right_marks),
                    )
                    for change in pair.changes
                ],
            )
            for pair in compare(left, right, self._indexer.embedder.embed_passages)
        ]

    def _side(self, document: Document, clean: CleanDocument) -> Side:
        sections = split_sections(clean)
        sentences = [
            [span for block in section.blocks for span in split_sentences(clean.text, block.start, block.end)]
            for section in sections
        ]
        if sum(map(len, sentences)) > MAX_SENTENCES:
            raise AppError(
                422,
                "too_long_to_compare",
                f"“{document.title}” has more than {MAX_SENTENCES} sentences, the limit here.",
            )
        return Side(clean.text, sections, self._section_vectors(clean, sections), sentences)

    def _section_vectors(self, clean: CleanDocument, sections: list[Section]) -> Vectors:
        """The text of a section can be longer than the model reads, so its paragraphs are averaged.

        The title of the document is left out here. It would make all sections of one document look alike.
        """
        texts: list[str] = []
        owners: list[int] = []
        for number, section in enumerate(sections):
            for block in section.blocks:
                texts.append(passage_text("", section.heading.split(" › ")[-1], clean.text[block.start : block.end]))
                owners.append(number)
        paragraphs = self._indexer.embedder.embed_passages(texts)
        sums = np.zeros((len(sections), paragraphs.shape[1]), dtype=np.float32)
        np.add.at(sums, owners, paragraphs)
        return normalised(sums)


def _heading(section: Section, document: Document) -> str:
    """The path without the title of the document, which every section would repeat."""
    return section.heading.removeprefix(f"{document.title} › ") or "Without a heading"


def _sentence(
    document: Document, clean: CleanDocument, side: Side, section: int | None, span: Span | None, marks: list[Span]
) -> SentenceOut | None:
    if span is None or section is None:
        return None
    start, end = span
    return SentenceOut(
        place=Place(
            document_id=document.id,
            title=document.title,
            heading=side.sections[section].heading,
            page_first=page_at(clean.pages, start),
            page_last=page_at(clean.pages, end - 1),
            page_kind=clean.page_kind,
            start=start,
            end=end,
        ),
        text=clean.text[start:end],
        marks=[(a - start, b - start) for a, b in marks],
    )
