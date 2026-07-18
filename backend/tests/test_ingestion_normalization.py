from __future__ import annotations

from app.ingestion.normalization import normalize_document
from app.ingestion.types import DocumentFormat, ParsedDocument, ParsedPage


def _document(*pages: str) -> ParsedDocument:
    return ParsedDocument(
        source_filename="guide.pdf",
        media_type="application/pdf",
        document_format=DocumentFormat.PDF,
        parser_name="pymupdf4llm",
        parser_version="test",
        pages=tuple(
            ParsedPage(page_number=index, markdown=markdown, provenance={})
            for index, markdown in enumerate(pages, start=1)
        ),
    )


def test_normalize_document_removes_majority_repeated_headers_and_footers() -> None:
    normalized = normalize_document(
        _document(
            "Cura Hospital\n\nImportant first page text\x00\n\nPage 1 of 2",
            "Cura Hospital\n\nImportant second page text\n\nPage 2 of 2",
        )
    )

    output = normalized.document
    assert output.pages[0].markdown == "Important first page text"
    assert output.pages[1].markdown == "Important second page text"
    assert normalized.report.removed_repeated_edge_lines == 4
    assert normalized.report.removed_control_characters == 1
    assert normalized.report.repeated_edge_line_keys == ("<page>", "cura hospital")
    assert output.pages[0].provenance["normalization"]["removed_repeated_edge_lines"] == 2


def test_normalize_document_does_not_remove_a_single_page_edge_line() -> None:
    normalized = normalize_document(_document("Cura Hospital\n\nImportant text\n\nPage 1"))

    assert normalized.document.pages[0].markdown == "Cura Hospital\n\nImportant text\n\nPage 1"
    assert normalized.report.removed_repeated_edge_lines == 0
