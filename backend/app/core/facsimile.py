"""The original PDF page as a picture, and where a span of the clean text sits on it."""

import ctypes
import io
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from app.core.cleaning import INSERTED, CleanDocument
from app.core.ingestion import PDFIUM

IMAGE_WIDTH = 1200
GRID = 10_000

Box = tuple[float, float, float, float]  # left, top, right, bottom as shares of the page


def render_page(path: Path, number: int) -> bytes:
    with PDFIUM:
        pdf = pdfium.PdfDocument(path)
        try:
            page = pdf[number - 1]
            # A poster-sized page would otherwise become a picture of many megabytes.
            scale = min(IMAGE_WIDTH / page.get_width(), 2 * IMAGE_WIDTH / page.get_height())
            image = page.render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf.close()
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def boxes(path: Path, document: CleanDocument, number: int, start: int, end: int) -> list[Box]:
    """Rectangles around the characters of a span, one per line, as far as they are on this page."""
    page_span = document.pages[number - 1]
    indexes = [i for i in document.source[max(start, page_span.start) : min(end, page_span.end)] if i != INSERTED]
    if not indexes:
        return []
    with PDFIUM:
        pdf = pdfium.PdfDocument(path)
        try:
            page = pdf[number - 1]
            text_page = page.get_textpage()
            found = []
            for first, last in _runs(indexes):
                for i in range(text_page.count_rects(first, last - first + 1)):
                    left, bottom, right, top = text_page.get_rect(i)
                    x1, y1 = _on_grid(page, left, top)
                    x2, y2 = _on_grid(page, right, bottom)
                    found.append((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
            return found
        finally:
            pdf.close()


def _on_grid(page: pdfium.PdfPage, x: float, y: float) -> tuple[float, float]:
    """From page units to a share of the displayed page. PDFium takes care of rotation and cropping."""
    grid_x, grid_y = ctypes.c_int(), ctypes.c_int()
    raw.FPDF_PageToDevice(page, 0, 0, GRID, GRID, 0, x, y, grid_x, grid_y)
    return grid_x.value / GRID, grid_y.value / GRID


def _runs(indexes: list[int]) -> list[tuple[int, int]]:
    """Consecutive character numbers, joined: [4, 5, 6, 9] gives (4, 6) and (9, 9)."""
    runs: list[tuple[int, int]] = []
    for index in sorted(set(indexes)):
        if runs and index == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], index)
        else:
            runs.append((index, index))
    return runs
