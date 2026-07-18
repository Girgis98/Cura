"""Format-specific, filesystem-read-only parser adapters.

The worker performs MIME validation before reaching this module.  The small
format resolver remains defensive so a future caller cannot accidentally parse
a known PDF as a text file merely because of a misleading filename.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from app.ingestion.types import DocumentFormat, JsonObject, JsonValue, ParsedDocument, ParsedPage


class DocumentParseError(ValueError):
    """Raised when a supported source cannot be parsed into safe text records."""


class UnsupportedDocumentTypeError(DocumentParseError):
    """Raised when neither the MIME type nor filename identifies a supported parser."""


_MIME_TO_FORMAT: dict[str, DocumentFormat] = {
    "application/pdf": DocumentFormat.PDF,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": DocumentFormat.DOCX,
    "text/markdown": DocumentFormat.MARKDOWN,
    "text/x-markdown": DocumentFormat.MARKDOWN,
    "text/html": DocumentFormat.HTML,
    "application/xhtml+xml": DocumentFormat.HTML,
    "text/plain": DocumentFormat.TEXT,
}
_SUFFIX_TO_FORMAT: dict[str, DocumentFormat] = {
    ".pdf": DocumentFormat.PDF,
    ".docx": DocumentFormat.DOCX,
    ".md": DocumentFormat.MARKDOWN,
    ".markdown": DocumentFormat.MARKDOWN,
    ".html": DocumentFormat.HTML,
    ".htm": DocumentFormat.HTML,
    ".txt": DocumentFormat.TEXT,
}


def resolve_document_format(
    source_filename: str | Path,
    media_type: str | None = None,
) -> DocumentFormat:
    """Return the supported format, rejecting a known MIME/suffix mismatch."""

    normalized_media_type = _normalize_media_type(media_type)
    mime_format = _MIME_TO_FORMAT.get(normalized_media_type) if normalized_media_type else None
    suffix_format = _SUFFIX_TO_FORMAT.get(Path(source_filename).suffix.casefold())

    if mime_format is not None and suffix_format is not None and mime_format is not suffix_format:
        raise DocumentParseError("The file extension does not match the declared media type")
    if mime_format is not None:
        return mime_format
    if suffix_format is not None:
        return suffix_format
    raise UnsupportedDocumentTypeError("The uploaded document type is not supported")


def parse_document(path: str | Path, *, media_type: str | None = None) -> ParsedDocument:
    """Dispatch a local, already-validated file to its parser.

    This function is intentionally free of storage/database behavior.  It does
    not fetch URLs, write extracted artifacts, or make model calls.
    """

    source_path = Path(path)
    if not source_path.is_file():
        raise DocumentParseError("The uploaded document is unavailable for parsing")

    document_format = resolve_document_format(source_path.name, media_type)
    normalized_media_type = _normalize_media_type(media_type) or _default_media_type(
        document_format
    )
    if document_format is DocumentFormat.PDF:
        return _parse_pdf(source_path, normalized_media_type)
    if document_format is DocumentFormat.DOCX:
        return _parse_docx(source_path, normalized_media_type)
    if document_format is DocumentFormat.MARKDOWN:
        return _parse_markdown(source_path, normalized_media_type)
    if document_format is DocumentFormat.HTML:
        return _parse_html(source_path, normalized_media_type)
    return _parse_text(source_path, normalized_media_type)


def _parse_pdf(path: Path, media_type: str) -> ParsedDocument:
    try:
        import pymupdf4llm  # type: ignore[import-untyped]
    except ImportError as error:  # pragma: no cover - exercised in deployment packaging
        raise DocumentParseError("PDF parsing is not installed") from error

    try:
        raw_pages = pymupdf4llm.to_markdown(
            str(path),
            page_chunks=True,
            write_images=False,
            embed_images=False,
            show_progress=False,
        )
    except Exception as error:
        raise DocumentParseError("The PDF could not be parsed") from error

    if not isinstance(raw_pages, Iterable) or isinstance(raw_pages, (str, bytes)):
        raise DocumentParseError("The PDF parser returned an unsupported page representation")

    pages: list[ParsedPage] = []
    for fallback_page_number, raw_page in enumerate(raw_pages, start=1):
        if not isinstance(raw_page, Mapping):
            raise DocumentParseError("The PDF parser returned malformed page metadata")
        text = raw_page.get("text")
        if not isinstance(text, str):
            raise DocumentParseError("The PDF parser returned a page without Markdown text")
        raw_metadata = raw_page.get("metadata")
        metadata = _json_object(raw_metadata) if isinstance(raw_metadata, Mapping) else {}
        page_number = _page_number(metadata, fallback_page_number)
        provenance = {
            str(key): _json_value(value)
            for key, value in raw_page.items()
            if key not in {"text", "words"}
        }
        pages.append(ParsedPage(page_number=page_number, markdown=text, provenance=provenance))

    if not pages:
        raise DocumentParseError("The PDF did not contain any pages")
    return ParsedDocument(
        source_filename=path.name,
        media_type=media_type,
        document_format=DocumentFormat.PDF,
        parser_name="pymupdf4llm",
        parser_version=_package_version("pymupdf4llm"),
        pages=tuple(pages),
    )


def _parse_docx(path: Path, media_type: str) -> ParsedDocument:
    try:
        from docx import Document as DocxDocument
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as error:  # pragma: no cover - exercised in deployment packaging
        raise DocumentParseError("DOCX parsing is not installed") from error

    try:
        document = DocxDocument(str(path))
    except Exception as error:
        raise DocumentParseError("The DOCX file could not be parsed") from error

    blocks: list[str] = []
    paragraph_count = 0
    table_count = 0
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            style = paragraph.style
            style_name = style.name if style is not None else None
            rendered = _render_docx_paragraph(paragraph.text, style_name)
            if rendered:
                blocks.append(rendered)
                paragraph_count += 1
        elif isinstance(child, CT_Tbl):
            rendered_table = _render_docx_table(Table(child, document))
            if rendered_table:
                blocks.append(rendered_table)
                table_count += 1

    markdown = "\n\n".join(blocks)
    return ParsedDocument(
        source_filename=path.name,
        media_type=media_type,
        document_format=DocumentFormat.DOCX,
        parser_name="python-docx",
        parser_version=_package_version("python-docx"),
        pages=(
            ParsedPage(
                page_number=None,
                markdown=markdown,
                provenance={
                    "paragraph_count": paragraph_count,
                    "table_count": table_count,
                    "page_number_available": False,
                },
            ),
        ),
    )


def _parse_markdown(path: Path, media_type: str) -> ParsedDocument:
    try:
        from markdown_it import MarkdownIt
    except ImportError as error:  # pragma: no cover - exercised in deployment packaging
        raise DocumentParseError("Markdown parsing is not installed") from error

    markdown = _read_text(path)
    try:
        tokens = MarkdownIt("commonmark").parse(markdown)
    except Exception as error:
        raise DocumentParseError("The Markdown file could not be parsed") from error

    heading_count = sum(token.type == "heading_open" for token in tokens)
    return ParsedDocument(
        source_filename=path.name,
        media_type=media_type,
        document_format=DocumentFormat.MARKDOWN,
        parser_name="markdown-it-py",
        parser_version=_package_version("markdown-it-py"),
        pages=(
            ParsedPage(
                page_number=None,
                markdown=markdown,
                provenance={"heading_count": heading_count, "token_count": len(tokens)},
            ),
        ),
    )


def _parse_html(path: Path, media_type: str) -> ParsedDocument:
    try:
        from bs4 import BeautifulSoup
    except ImportError as error:  # pragma: no cover - exercised in deployment packaging
        raise DocumentParseError("HTML parsing is not installed") from error

    source = _read_text(path)
    try:
        soup = BeautifulSoup(source, "html.parser")
    except Exception as error:
        raise DocumentParseError("The HTML file could not be parsed") from error

    for element in soup(["script", "style", "noscript", "template", "svg", "canvas"]):
        element.decompose()
    root = soup.body or soup
    markdown, block_count = _html_to_markdown(root)
    return ParsedDocument(
        source_filename=path.name,
        media_type=media_type,
        document_format=DocumentFormat.HTML,
        parser_name="beautifulsoup4",
        parser_version=_package_version("beautifulsoup4"),
        pages=(
            ParsedPage(
                page_number=None,
                markdown=markdown,
                provenance={"block_count": block_count, "source_character_count": len(source)},
            ),
        ),
    )


def _parse_text(path: Path, media_type: str) -> ParsedDocument:
    return ParsedDocument(
        source_filename=path.name,
        media_type=media_type,
        document_format=DocumentFormat.TEXT,
        parser_name="python-text",
        parser_version=None,
        pages=(
            ParsedPage(
                page_number=None,
                markdown=_read_text(path),
                provenance={"page_number_available": False},
            ),
        ),
    )


def _render_docx_paragraph(text: str, style_name: str | None) -> str:
    normalized = " ".join(text.split())
    if not normalized:
        return ""
    heading_match = re.fullmatch(r"heading\s+([1-6])", (style_name or "").strip(), re.IGNORECASE)
    if heading_match is None:
        return normalized
    return f"{'#' * int(heading_match.group(1))} {normalized}"


def _render_docx_table(table: Any) -> str:
    rows = [
        [" ".join(cell.text.split()).replace("|", "\\|") for cell in row.cells]
        for row in table.rows
    ]
    rows = [row for row in rows if any(cell for cell in row)]
    if not rows:
        return ""
    column_count = max(len(row) for row in rows)
    normalized_rows = [row + [""] * (column_count - len(row)) for row in rows]
    header = normalized_rows[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in normalized_rows[1:])
    return "\n".join(lines)


def _html_to_markdown(root: Any) -> tuple[str, int]:
    block_names = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "table"}
    blocks: list[str] = []
    for element in root.find_all(block_names):
        parent = element.find_parent(block_names)
        if parent is not None:
            continue
        rendered = _render_html_block(element)
        if rendered:
            blocks.append(rendered)
    if not blocks:
        fallback = " ".join(root.get_text(" ", strip=True).split())
        if fallback:
            blocks.append(fallback)
    return "\n\n".join(blocks), len(blocks)


def _render_html_block(element: Any) -> str:
    name = str(element.name).casefold()
    text = _collapse_html_text(element.get_text(" ", strip=True))
    if not text and name != "table":
        return ""
    if name.startswith("h") and len(name) == 2 and name[1].isdigit():
        return f"{'#' * int(name[1])} {text}"
    if name == "li":
        return f"- {text}"
    if name == "blockquote":
        return "\n".join(f"> {line}" for line in text.splitlines())
    if name == "pre":
        return f"```\n{element.get_text()}\n```"
    if name == "table":
        rows = []
        for row in element.find_all("tr"):
            cells = [
                _collapse_html_text(cell.get_text(" ", strip=True))
                for cell in row.find_all(["th", "td"])
            ]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        column_count = max(len(row) for row in rows)
        normalized_rows = [row + [""] * (column_count - len(row)) for row in rows]
        header = normalized_rows[0]
        lines = [
            "| " + " | ".join(cell.replace("|", "\\|") for cell in header) + " |",
            "| " + " | ".join("---" for _ in header) + " |",
        ]
        lines.extend(
            "| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |"
            for row in normalized_rows[1:]
        )
        return "\n".join(lines)
    return text


def _collapse_html_text(value: str) -> str:
    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join(value.split()))


def _read_text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError as error:
        raise DocumentParseError("The uploaded document could not be read") from error


def _page_number(metadata: JsonObject, fallback: int) -> int:
    raw_value = metadata.get("page_number", metadata.get("page", fallback))
    if isinstance(raw_value, bool):
        return fallback
    if isinstance(raw_value, int) and raw_value > 0:
        return raw_value
    if isinstance(raw_value, str) and raw_value.isdigit() and int(raw_value) > 0:
        return int(raw_value)
    return fallback


def _json_object(value: Mapping[object, object]) -> JsonObject:
    return {str(key): _json_value(item) for key, item in value.items()}


def _json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return _json_object(value)
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    return str(value)


def _normalize_media_type(media_type: str | None) -> str:
    if media_type is None:
        return ""
    return media_type.split(";", maxsplit=1)[0].strip().casefold()


def _default_media_type(document_format: DocumentFormat) -> str:
    for media_type, known_format in _MIME_TO_FORMAT.items():
        if known_format is document_format:
            return media_type
    raise AssertionError(f"Missing media type for {document_format}")


def _package_version(distribution_name: str) -> str | None:
    try:
        return version(distribution_name)
    except PackageNotFoundError:
        return None
