"""Turn the bytes of a file into pages of lines.

Every line remembers where its first character sits in the source (`start`), because later stages must be able to point
back at the page. PDFium numbers the characters of a page; for a text file it is the position in the decoded text.
"""

import ctypes
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

import pypdfium2 as pdfium
import pypdfium2.raw as raw

# PDFium is not safe to call from two threads at once.
PDFIUM = threading.Lock()

# PDFium writes one of these where a line ended in a hyphen, and drops the line break that followed.
HYPHEN_BREAKS = ("\x02", "\ufffe")

MIN_READABLE_CHARACTERS = 20


class DocumentError(Exception):
    """The file cannot be used. The message is written for the person who uploaded it."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    start: int
    baseline: float  # distance from the bottom of the page; larger is higher
    left: float = 0.0
    size: float = 0.0
    bold: bool = False
    hyphen_break: bool = False


@dataclass(frozen=True, slots=True)
class RawPage:
    number: int
    lines: list[Line]


@dataclass(frozen=True, slots=True)
class RawDocument:
    kind: str  # "pdf" or "txt"
    pages: list[RawPage]
    title: str = ""
    author: str = ""
    written_on: date | None = None
    unreadable_pages: list[int] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ReadLimits:
    pages: int
    characters: int
    seconds: float


def read_document(data: bytes, filename: str, limits: ReadLimits) -> RawDocument:
    if not data:
        raise DocumentError("empty_file", "This file is empty.")
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ("pdf", "txt"):
        raise DocumentError("unsupported_type", "Only PDF and TXT files can be added.")
    looks_like_pdf = b"%PDF-" in data[:1024]
    if extension == "pdf":
        if not looks_like_pdf:
            raise DocumentError("damaged_pdf", "The name ends in .pdf, but the content is not a PDF.")
        document = _read_pdf(data, limits)
    else:
        if looks_like_pdf:
            raise DocumentError("unsupported_type", "The name ends in .txt, but the content is a PDF. Rename the file.")
        document = _read_text(data, limits)
    readable = sum(ch.isalnum() for page in document.pages for line in page.lines for ch in line.text)
    if readable < MIN_READABLE_CHARACTERS:
        if document.kind == "pdf":
            raise DocumentError(
                "scanned_pdf",
                "No text was found in this PDF. It is probably a scan, and scanned pages are not supported. "
                "Run it through text recognition (OCR) first and add the result.",
            )
        raise DocumentError("empty_file", "This file has no readable text.")
    return document


# --- PDF ---------------------------------------------------------------------------------------------------------


def _read_pdf(data: bytes, limits: ReadLimits) -> RawDocument:
    deadline = time.monotonic() + limits.seconds
    with PDFIUM:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if getattr(error, "err_code", None) == raw.FPDF_ERR_PASSWORD:
                raise DocumentError("locked_pdf", "This PDF needs a password. Save a copy without one.") from error
            raise DocumentError("damaged_pdf", "This PDF is damaged and could not be opened.") from error
        try:
            if len(pdf) > limits.pages:
                raise DocumentError("too_many_pages", f"This PDF has {len(pdf)} pages. The limit is {limits.pages}.")
            pages: list[RawPage] = []
            characters = 0
            for index in range(len(pdf)):
                if time.monotonic() > deadline:
                    raise DocumentError(
                        "reading_timeout",
                        f"Reading stopped at page {index + 1} after {limits.seconds:g} seconds. Split the file.",
                    )
                lines = _read_pdf_page(pdf, index, limits.characters - characters)
                characters += sum(len(line.text) for line in lines)
                pages.append(RawPage(index + 1, lines))
            metadata = pdf.get_metadata_dict()
        finally:
            pdf.close()
    return RawDocument(
        kind="pdf",
        pages=pages,
        title=_metadata_value(metadata.get("Title", "")),
        author=_metadata_value(metadata.get("Author", "")),
        written_on=_pdf_date(metadata.get("CreationDate", "")),
        unreadable_pages=[page.number for page in pages if not page.lines],
    )


def _read_pdf_page(pdf: pdfium.PdfDocument, index: int, characters_left: int) -> list[Line]:
    try:
        page = pdf[index]
        text_page = page.get_textpage()
    except pdfium.PdfiumError as error:
        raise DocumentError("damaged_pdf", f"Page {index + 1} of this PDF is damaged.") from error
    try:
        count = text_page.count_chars()
        if count > characters_left:
            raise too_much_text()
        characters = [_character(raw.FPDFText_GetUnicode(text_page, i)) for i in range(count)]
        lines: list[Line] = []
        start = 0
        for i, character in enumerate([*characters, "\n"]):
            if character in "\r\n" or character in HYPHEN_BREAKS:
                line = _pdf_line(text_page, characters, start, i, character in HYPHEN_BREAKS)
                if line:
                    lines.append(line)
                start = i + 1
        return lines
    finally:
        text_page.close()
        page.close()


def _pdf_line(text_page: pdfium.PdfTextPage, characters: list[str], start: int, end: int, hyphen: bool) -> Line | None:
    while start < end and characters[start].isspace():
        start += 1
    while end > start and characters[end - 1].isspace():
        end -= 1
    if start == end:
        return None
    x, y = ctypes.c_double(), ctypes.c_double()
    raw.FPDFText_GetCharOrigin(text_page, start, x, y)
    sizes = Counter(
        round(raw.FPDFText_GetFontSize(text_page, i), 1) for i in range(start, end, max(1, (end - start) // 8))
    )
    return Line(
        text="".join(characters[start:end]),
        start=start,
        baseline=y.value,
        left=x.value,
        size=sizes.most_common(1)[0][0],
        bold=_is_bold(text_page, start) and _is_bold(text_page, end - 1),
        hyphen_break=hyphen,
    )


def _is_bold(text_page: pdfium.PdfTextPage, index: int) -> bool:
    buffer = ctypes.create_string_buffer(128)
    raw.FPDFText_GetFontInfo(text_page, index, buffer, len(buffer), None)
    name = buffer.value.decode("utf-8", "ignore").lower()
    return any(word in name for word in ("bold", "black", "heavy"))


def _character(code: int) -> str:
    # Broken fonts can yield half of a surrogate pair, which cannot be stored as UTF-8.
    return "\ufffd" if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF else chr(code)


def _metadata_value(value: str) -> str:
    value = " ".join(value.split())
    return "" if value.strip("()").lower() in ("", "anonymous", "unspecified", "untitled") else value[:200]


def _pdf_date(value: str) -> date | None:
    match = re.match(r"D:(\d{4})(\d{2})(\d{2})", value)
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


# --- Text --------------------------------------------------------------------------------------------------------


def _read_text(data: bytes, limits: ReadLimits) -> RawDocument:
    text = _decode(data)
    if len(text) > limits.characters:
        raise too_much_text()
    pages: list[RawPage] = []
    lines: list[Line] = []
    position = 0
    for piece in re.split(r"(\r\n|\n|\r|\f)", text):
        if piece == "\f":
            pages.append(RawPage(len(pages) + 1, lines))
            lines = []
        elif piece not in ("\r\n", "\n", "\r"):
            # Blank lines are kept: in a text file they are what separates paragraphs.
            stripped = piece.strip()
            offset = len(piece) - len(piece.lstrip()) if stripped else 0
            lines.append(Line(stripped, position + offset, baseline=-float(len(lines)), left=float(offset)))
        position += len(piece)
    pages.append(RawPage(len(pages) + 1, lines))
    if len(pages) > limits.pages:
        raise DocumentError("too_many_pages", f"This file has {len(pages)} pages. The limit is {limits.pages}.")
    return RawDocument(kind="txt", pages=pages)


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    elif b"\0" in data:
        encodings = []
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        control = sum(ch < " " and ch not in "\t\n\r\f" for ch in text)
        if control <= len(text) / 100:
            return text
    raise DocumentError("not_text", "This file is not plain text. Save it as UTF-8 text and add it again.")


def too_much_text() -> DocumentError:
    return DocumentError("too_much_text", "This document has more text than the limit allows. Split it into parts.")
