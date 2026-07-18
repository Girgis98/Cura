"""Structure-aware, token-bounded Markdown chunking."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

import tiktoken
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.ingestion.types import IngestionChunk, JsonObject, ParsedDocument, ParsedPage

_HEADERS: list[tuple[str, str]] = [
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
    ("#####", "h5"),
    ("######", "h6"),
]
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}", re.MULTILINE)


def count_tokens(text: str, *, encoding_name: str = "cl100k_base") -> int:
    """Count tokens deterministically for chunk bounds and persisted metadata."""

    return len(tiktoken.get_encoding(encoding_name).encode(text, disallowed_special=()))


def chunk_document(
    document: ParsedDocument,
    *,
    chunk_size_tokens: int = 400,
    chunk_overlap_tokens: int = 60,
    minimum_chunk_tokens: int = 40,
    encoding_name: str = "cl100k_base",
) -> tuple[IngestionChunk, ...]:
    """Split each page independently while retaining headings and provenance.

    Pages are deliberately never joined merely to fill a chunk budget.  A
    heading path is prepended to later child chunks when recursive splitting
    would otherwise lose the semantic section context.
    """

    _validate_chunk_settings(
        chunk_size_tokens=chunk_size_tokens,
        chunk_overlap_tokens=chunk_overlap_tokens,
        minimum_chunk_tokens=minimum_chunk_tokens,
    )
    header_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=_HEADERS, strip_headers=False)
    chunks: list[IngestionChunk] = []
    for page in document.pages:
        chunks.extend(
            _chunk_page(
                document,
                page,
                header_splitter=header_splitter,
                chunk_size_tokens=chunk_size_tokens,
                chunk_overlap_tokens=chunk_overlap_tokens,
                minimum_chunk_tokens=minimum_chunk_tokens,
                encoding_name=encoding_name,
                start_index=len(chunks),
            )
        )
    return tuple(chunks)


def _chunk_page(
    document: ParsedDocument,
    page: ParsedPage,
    *,
    header_splitter: MarkdownHeaderTextSplitter,
    chunk_size_tokens: int,
    chunk_overlap_tokens: int,
    minimum_chunk_tokens: int,
    encoding_name: str,
    start_index: int,
) -> list[IngestionChunk]:
    markdown = page.markdown.strip()
    if not markdown:
        return []
    sections = header_splitter.split_text(markdown)
    if not sections:
        return []

    records: list[IngestionChunk] = []
    next_index = start_index
    for section in sections:
        heading_path = _heading_path(section.metadata)
        section_title = heading_path[-1] if heading_path else None
        heading_context = _heading_context(heading_path)
        pieces = _split_section(
            section.page_content,
            heading_context=heading_context,
            chunk_size_tokens=chunk_size_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            encoding_name=encoding_name,
        )
        pieces = _merge_small_final_piece(
            pieces,
            minimum_chunk_tokens=minimum_chunk_tokens,
            maximum_chunk_tokens=chunk_size_tokens,
            encoding_name=encoding_name,
        )
        for content in pieces:
            token_count = count_tokens(content, encoding_name=encoding_name)
            records.append(
                IngestionChunk(
                    chunk_index=next_index,
                    content=content,
                    page_number=page.page_number,
                    page_end=page.page_number,
                    section_title=section_title,
                    chunk_type=_chunk_type(content),
                    token_count=token_count,
                    content_checksum=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    metadata=_chunk_metadata(document, page, heading_path),
                )
            )
            next_index += 1
    return records


def _split_section(
    text: str,
    *,
    heading_context: str,
    chunk_size_tokens: int,
    chunk_overlap_tokens: int,
    encoding_name: str,
) -> list[str]:
    context_tokens = (
        count_tokens(heading_context, encoding_name=encoding_name) if heading_context else 0
    )
    effective_size = max(1, chunk_size_tokens - context_tokens)
    effective_overlap = min(chunk_overlap_tokens, max(0, effective_size - 1))
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name=encoding_name,
        chunk_size=effective_size,
        chunk_overlap=effective_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=True,
    )
    raw_pieces = splitter.split_text(text)
    pieces = [
        _with_heading_context(piece.strip(), heading_context)
        for piece in raw_pieces
        if piece.strip()
    ]
    return _enforce_token_limit(
        pieces,
        maximum_tokens=chunk_size_tokens,
        encoding_name=encoding_name,
    )


def _with_heading_context(piece: str, heading_context: str) -> str:
    if not heading_context or piece.lstrip().startswith("#"):
        return piece
    return f"{heading_context}\n\n{piece}"


def _enforce_token_limit(
    pieces: Iterable[str],
    *,
    maximum_tokens: int,
    encoding_name: str,
) -> list[str]:
    encoding = tiktoken.get_encoding(encoding_name)
    bounded: list[str] = []
    for piece in pieces:
        token_ids = encoding.encode(piece, disallowed_special=())
        if len(token_ids) <= maximum_tokens:
            bounded.append(piece)
            continue
        for offset in range(0, len(token_ids), maximum_tokens):
            bounded_piece = encoding.decode(token_ids[offset : offset + maximum_tokens]).strip()
            if bounded_piece:
                bounded.append(bounded_piece)
    return bounded


def _merge_small_final_piece(
    pieces: list[str],
    *,
    minimum_chunk_tokens: int,
    maximum_chunk_tokens: int,
    encoding_name: str,
) -> list[str]:
    if len(pieces) < 2:
        return pieces
    if count_tokens(pieces[-1], encoding_name=encoding_name) >= minimum_chunk_tokens:
        return pieces
    merged = f"{pieces[-2].rstrip()}\n\n{pieces[-1].lstrip()}"
    if count_tokens(merged, encoding_name=encoding_name) > maximum_chunk_tokens:
        return pieces
    return [*pieces[:-2], merged]


def _heading_path(metadata: dict[str, str]) -> tuple[str, ...]:
    return tuple(metadata[key] for key in ("h1", "h2", "h3", "h4", "h5", "h6") if metadata.get(key))


def _heading_context(heading_path: tuple[str, ...]) -> str:
    return "\n".join(f"{'#' * level} {title}" for level, title in enumerate(heading_path, start=1))


def _chunk_metadata(
    document: ParsedDocument,
    page: ParsedPage,
    heading_path: tuple[str, ...],
) -> JsonObject:
    return {
        "source_filename": document.source_filename,
        "parser_name": document.parser_name,
        "parser_version": document.parser_version,
        "page_number": page.page_number,
        "heading_path": list(heading_path),
        "page_provenance": dict(page.provenance),
    }


def _chunk_type(content: str) -> str:
    if _TABLE_SEPARATOR.search(content):
        return "table"
    if "```" in content:
        return "code"
    return "text"


def _validate_chunk_settings(
    *,
    chunk_size_tokens: int,
    chunk_overlap_tokens: int,
    minimum_chunk_tokens: int,
) -> None:
    if chunk_size_tokens < 1:
        raise ValueError("chunk_size_tokens must be positive")
    if not 0 <= chunk_overlap_tokens < chunk_size_tokens:
        raise ValueError(
            "chunk_overlap_tokens must be non-negative and smaller than chunk_size_tokens"
        )
    if minimum_chunk_tokens < 1:
        raise ValueError("minimum_chunk_tokens must be positive")
