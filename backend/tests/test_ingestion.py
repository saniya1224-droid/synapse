import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest
from reportlab.lib.pdfencrypt import StandardEncryption

from app.core.ingestion import DocumentError, ReadLimits, read_document
from tests.helpers import drawn_pdf, pdf

LIMITS = ReadLimits(pages=10, characters=100_000, seconds=30)
SENTENCE = "The gauge is mounted above the water."


def refusal(data: bytes, name: str, limits: ReadLimits = LIMITS) -> str:
    with pytest.raises(DocumentError) as caught:
        read_document(data, name, limits)
    return caught.value.code


def test_pdf_lines_point_at_pdfium_characters() -> None:
    data = pdf([(700, SENTENCE), (685, "  It has two leading spaces.")], [(700, "A second page with more words.")])
    document = read_document(data, "a.pdf", LIMITS)
    assert [page.number for page in document.pages] == [1, 2]
    source = pdfium.PdfDocument(data)
    for page in document.pages:
        text_page = source[page.number - 1].get_textpage()
        for line in page.lines:
            characters = [chr(raw.FPDFText_GetUnicode(text_page, line.start + i)) for i in range(len(line.text))]
            assert "".join(characters) == line.text


def test_pdf_keeps_size_weight_and_position() -> None:
    lines = [(700.0, "Heading here", "Helvetica-Bold", 16.0), (670.0, SENTENCE, "Helvetica", 11.0)]
    heading, body = read_document(pdf(lines), "a.pdf", LIMITS).pages[0].lines
    assert (heading.size, heading.bold, round(heading.baseline)) == (16.0, True, 700)
    assert (body.size, body.bold, round(body.baseline)) == (11.0, False, 670)


def test_pdf_metadata() -> None:
    def draw(canvas: object) -> None:
        canvas.setTitle("Annual plan")  # type: ignore[attr-defined]
        canvas.setAuthor("Finance")  # type: ignore[attr-defined]
        canvas.drawString(72, 700, SENTENCE)  # type: ignore[attr-defined]

    document = read_document(drawn_pdf(draw), "a.pdf", LIMITS)
    assert (document.title, document.author) == ("Annual plan", "Finance")
    # ReportLab writes "untitled" and "anonymous" when nothing is set. That is not a title.
    unnamed = read_document(pdf([(700, SENTENCE)]), "a.pdf", LIMITS)
    assert (unnamed.title, unnamed.author) == ("", "")


def test_scanned_pdf_is_refused() -> None:
    picture_only = drawn_pdf(lambda canvas: canvas.rect(50, 50, 400, 600, fill=1))
    assert refusal(picture_only, "scan.pdf") == "scanned_pdf"


def test_pages_without_text_are_listed() -> None:
    document = read_document(pdf([(700, SENTENCE)], [], [(700, SENTENCE)]), "a.pdf", LIMITS)
    assert document.unreadable_pages == [2]


def test_locked_and_damaged_pdfs_are_told_apart() -> None:
    locked = pdf([(700, SENTENCE)], encrypt=StandardEncryption("secret", "owner"))
    assert refusal(locked, "a.pdf") == "locked_pdf"
    assert refusal(b"%PDF-1.7\n" + b"nonsense " * 50, "a.pdf") == "damaged_pdf"
    assert refusal(b"just some words, not a pdf at all", "a.pdf") == "damaged_pdf"


def test_limits() -> None:
    three_pages = pdf(*[[(700, SENTENCE)]] * 3)
    assert refusal(three_pages, "a.pdf", ReadLimits(2, 100_000, 30)) == "too_many_pages"
    assert refusal(three_pages, "a.pdf", ReadLimits(10, 60, 30)) == "too_much_text"
    assert refusal(three_pages, "a.pdf", ReadLimits(10, 100_000, -1)) == "reading_timeout"
    assert refusal(b"word " * 100, "a.txt", ReadLimits(10, 60, 30)) == "too_much_text"
    assert refusal(b"some words\f" * 5, "a.txt", ReadLimits(2, 1000, 30)) == "too_many_pages"


@pytest.mark.parametrize(("name", "code"), [("a.docx", "unsupported_type"), ("noextension", "unsupported_type")])
def test_other_types_are_refused(name: str, code: str) -> None:
    assert refusal(b"some words", name) == code


def test_a_pdf_named_txt_is_refused() -> None:
    assert refusal(pdf([(700, SENTENCE)]), "a.txt") == "unsupported_type"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_text_encodings(encoding: str) -> None:
    text = "Die Größe der Anlage beträgt zwölf Meter."
    document = read_document(text.encode(encoding), "a.txt", LIMITS)
    assert document.pages[0].lines[0].text == text


def test_text_that_is_not_text() -> None:
    assert refusal(bytes(range(256)) * 4, "a.txt") == "not_text"
    assert refusal(b"", "a.txt") == "empty_file"
    assert refusal(b"  \n\n  ", "a.txt") == "empty_file"


def test_text_offsets_and_pages() -> None:
    text = "First line of the file.\r\n\r\n  Indented line follows.\n\fSecond page starts here."
    document = read_document(text.encode(), "a.txt", LIMITS)
    assert [page.number for page in document.pages] == [1, 2]
    for page in document.pages:
        for line in page.lines:
            assert text[line.start : line.start + len(line.text)] == line.text
