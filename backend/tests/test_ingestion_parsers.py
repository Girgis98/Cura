from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from app.ingestion.parsers import DocumentParseError, parse_document, resolve_document_format
from app.ingestion.types import DocumentFormat
from docx import Document as DocxDocument


def test_resolve_document_format_rejects_known_mime_suffix_mismatch() -> None:
    with pytest.raises(DocumentParseError, match="extension"):
        resolve_document_format("guidance.pdf", "text/plain")


def test_parse_markdown_html_and_text(tmp_path: Path) -> None:
    markdown_path = tmp_path / "guide.md"
    markdown_path.write_text("# Heading\n\nUseful content", encoding="utf-8")
    html_path = tmp_path / "guide.html"
    html_path.write_text(
        "<html><body><h1>Heading</h1><p>Useful <b>content</b>."
        "</p><script>bad()</script></body></html>",
        encoding="utf-8",
    )
    text_path = tmp_path / "guide.txt"
    text_path.write_bytes(b"Plain\r\ntext")

    markdown = parse_document(markdown_path, media_type="text/markdown; charset=utf-8")
    html = parse_document(html_path, media_type="text/html")
    text = parse_document(text_path, media_type="text/plain")

    assert markdown.document_format is DocumentFormat.MARKDOWN
    assert markdown.pages[0].markdown == "# Heading\n\nUseful content"
    assert markdown.pages[0].provenance["heading_count"] == 1
    assert html.document_format is DocumentFormat.HTML
    assert "# Heading" in html.pages[0].markdown
    assert "Useful content." in html.pages[0].markdown
    assert "bad" not in html.pages[0].markdown
    assert text.document_format is DocumentFormat.TEXT
    assert text.pages[0].markdown == "Plain\r\ntext"


def test_parse_docx_preserves_heading_and_table_structure(tmp_path: Path) -> None:
    path = tmp_path / "guide.docx"
    document = DocxDocument()
    document.add_heading("Medication guidance", level=1)
    document.add_paragraph("Use the approved information leaflet.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Medication"
    table.cell(0, 1).text = "Instruction"
    table.cell(1, 0).text = "Aspirin"
    table.cell(1, 1).text = "Ask a clinician"
    document.save(path)

    parsed = parse_document(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert parsed.document_format is DocumentFormat.DOCX
    assert parsed.pages[0].page_number is None
    assert "# Medication guidance" in parsed.pages[0].markdown
    assert "| Medication | Instruction |" in parsed.pages[0].markdown
    assert parsed.pages[0].provenance["table_count"] == 1


def test_parse_pdf_retains_page_markdown_and_page_provenance(tmp_path: Path) -> None:
    path = tmp_path / "guide.pdf"
    document = pymupdf.open()
    for page_number in (1, 2):
        page = document.new_page()
        page.insert_text((72, 72), f"Patient guide page {page_number}")
    document.save(path)
    document.close()

    parsed = parse_document(path, media_type="application/pdf")

    assert parsed.document_format is DocumentFormat.PDF
    assert [page.page_number for page in parsed.pages] == [1, 2]
    assert all("Patient guide" in page.markdown for page in parsed.pages)
    assert all("metadata" in page.provenance for page in parsed.pages)
    assert parsed.pages[0].provenance["metadata"]["page_number"] == 1
