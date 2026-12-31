"""Files to upload and a small stand-in for the embedding model."""

import io
import re
import zlib
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from app.core.embedding import Vectors, normalised


class StandInEmbedder:
    """Each word adds to one of 256 places. Texts that share words are similar; it knows nothing about meaning."""

    name = "stand-in"
    dimension = 256

    def count_tokens(self, text: str) -> int:
        return len(re.findall(r"\w+|[^\w\s]", text))

    def embed_passages(self, texts: Sequence[str]) -> Vectors:
        vectors = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                vectors[row, zlib.crc32(word.encode()) % self.dimension] += 1
        return normalised(vectors)

    def embed_query(self, text: str) -> Vectors:
        vector: Vectors = self.embed_passages([text])[0]
        return vector


def pdf(*pages: Sequence[tuple[float, str] | tuple[float, str, str, float]], **options: Any) -> bytes:
    """A PDF from lines at fixed heights: (height, text) or (height, text, font, size)."""

    def draw(canvas: Canvas) -> None:
        for page in pages:
            for line in page:
                height, text, font, size = line if len(line) == 4 else (*line, "Helvetica", 11.0)
                canvas.setFont(font, size)
                canvas.drawString(72, height, text)
            canvas.showPage()

    return drawn_pdf(draw, **options)


def drawn_pdf(draw: Callable[[Canvas], None], **options: Any) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=1, **options)
    draw(canvas)
    canvas.save()
    return buffer.getvalue()
