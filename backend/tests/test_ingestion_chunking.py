from __future__ import annotations

from app.ingestion.chunking import chunk_document
from app.ingestion.types import DocumentFormat, ParsedDocument, ParsedPage


def _document() -> ParsedDocument:
    return ParsedDocument(
        source_filename="guide.md",
        media_type="text/markdown",
        document_format=DocumentFormat.MARKDOWN,
        parser_name="markdown-it-py",
        parser_version="test",
        pages=(
            ParsedPage(
                page_number=1,
                markdown=(
                    "# Medication guide\n\n"
                    "General information that introduces the approved guidance.\n\n"
                    "## Aspirin\n\n"
                    "Aspirin information explains that questions about personal dosing should go "
                    "to a clinician. The guidance repeats enough ordinary words to create multiple "
                    "token bounded chunks for this one section."
                ),
                provenance={"page_box_count": 2},
            ),
            ParsedPage(
                page_number=2,
                markdown=(
                    "# Reference table\n\n"
                    "| Topic | Next step |\n"
                    "| --- | --- |\n"
                    "| Medication question | Ask a clinician |"
                ),
                provenance={},
            ),
        ),
    )


def test_chunk_document_respects_token_bounds_and_preserves_page_heading_metadata() -> None:
    chunks = chunk_document(
        _document(),
        chunk_size_tokens=30,
        chunk_overlap_tokens=4,
        minimum_chunk_tokens=1,
    )

    assert chunks
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.token_count <= 30 for chunk in chunks)
    assert {chunk.page_number for chunk in chunks} == {1, 2}
    assert all(chunk.page_number == chunk.page_end for chunk in chunks)
    assert any(chunk.section_title == "Aspirin" for chunk in chunks)
    assert any(chunk.chunk_type == "table" and chunk.page_number == 2 for chunk in chunks)
    assert all(chunk.metadata["source_filename"] == "guide.md" for chunk in chunks)
    assert all(len(chunk.content_checksum) == 64 for chunk in chunks)


def test_chunk_document_keeps_page_boundaries_even_when_combining_would_fill_budget() -> None:
    chunks = chunk_document(
        _document(),
        chunk_size_tokens=200,
        chunk_overlap_tokens=10,
        minimum_chunk_tokens=1,
    )

    page_one_chunks = [chunk for chunk in chunks if chunk.page_number == 1]
    page_two_chunks = [chunk for chunk in chunks if chunk.page_number == 2]
    assert page_one_chunks
    assert page_two_chunks
    assert all("Reference table" not in chunk.content for chunk in page_one_chunks)
    assert all("Medication guide" not in chunk.content for chunk in page_two_chunks)
