"""Build the sample files from `evaluation/sources`: `uv run python -m evaluation.build_corpus`.

The PDFs have what makes real ones awkward: a header and footer on every page, wrapped and justified lines, lists and a
table. The output is the same every time, so the files are kept in the project.
"""

import json
from pathlib import Path
from typing import Any

from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table

FOLDER = Path(__file__).parent
COMPANY = "Tarnholt Instruments"


def read_source(path: Path) -> tuple[dict[str, str], str]:
    head, body = path.read_text(encoding="utf-8").split("\n\n", 1)
    return dict(line.split(": ", 1) for line in head.splitlines()), body


def build_pdf(target: Path, details: dict[str, str], body: str) -> None:
    sheet = getSampleStyleSheet()
    text = ParagraphStyle("text", parent=sheet["BodyText"], fontSize=11, leading=15, alignment=TA_JUSTIFY, spaceAfter=7)
    item = ParagraphStyle("item", parent=text, leftIndent=12, bulletIndent=0, spaceAfter=3)
    styles = {
        "# ": ParagraphStyle("one", parent=sheet["Heading1"], fontSize=17, leading=21, spaceBefore=16),
        "## ": ParagraphStyle("two", parent=sheet["Heading2"], fontSize=13, leading=17, spaceBefore=10),
    }
    story: list[Any] = [
        Paragraph(details["title"], ParagraphStyle("title", parent=sheet["Title"], fontSize=24, leading=30))
    ]
    for block in body.strip().split("\n\n"):
        lines = block.splitlines()
        marker = lines[0].split(" ")[0] + " "
        if marker in styles:
            story.append(Paragraph(lines[0][len(marker) :], styles[marker]))
            lines = lines[1:]
        if not lines:
            continue
        if lines[0].startswith("|"):
            story.append(Table([[cell.strip() for cell in line.strip("| ").split(" | ")] for line in lines]))
        elif lines[0].startswith("- "):
            story.extend(Paragraph(line[2:], item, bulletText="•") for line in lines)
        else:
            story.append(Paragraph(" ".join(lines), text))

    def margins(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawString(25 * mm, 283 * mm, f"{COMPANY} | {details['title']}")
        canvas.drawRightString(185 * mm, 283 * mm, "Internal")
        canvas.drawCentredString(105 * mm, 12 * mm, f"Page {document.page}")
        canvas.restoreState()

    SimpleDocTemplate(
        str(target),
        pagesize=A4,
        leftMargin=25 * mm,
        rightMargin=25 * mm,
        topMargin=25 * mm,
        bottomMargin=25 * mm,
        title=details["title"],
        author=details["author"],
        invariant=1,
    ).build(story, onFirstPage=margins, onLaterPages=margins)


def main() -> None:
    corpus = FOLDER / "corpus"
    corpus.mkdir(exist_ok=True)
    manifest = []
    for path in sorted((FOLDER / "sources").glob("*.txt")):
        details, body = read_source(path)
        target = corpus / f"{path.stem}.{details['format']}"
        if details["format"] == "pdf":
            build_pdf(target, details, body)
        else:
            target.write_text(body, encoding="utf-8", newline="\n")
        manifest.append({"file": target.name, **{key: details[key] for key in ("title", "author", "date")}})
    (corpus / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(manifest)} files in {corpus}")


if __name__ == "__main__":
    main()
