"""Text normalization and repeated PDF header/footer removal."""

from __future__ import annotations

import re
import unicodedata

from app.ingestion.types import (
    JsonObject,
    NormalizationReport,
    NormalizedDocument,
    ParsedDocument,
    ParsedPage,
)

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_LINES = re.compile(r"\n{3,}")
_LEADING_MARKUP = re.compile(r"^[#>*\-\s]+")
_PAGE_NUMBERS = re.compile(r"\b(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?\b", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")


def normalize_document(
    document: ParsedDocument,
    *,
    edge_line_depth: int = 2,
    minimum_repeated_pages: int = 2,
    repeated_page_ratio: float = 0.6,
) -> NormalizedDocument:
    """Normalize page text and strip repeated lines only at page edges.

    Repetition must occur on a majority of pages and only in the first or last
    few non-empty lines.  This intentionally avoids deleting useful repeated
    body content such as dosage tables or a recurring clinical warning.
    """

    if edge_line_depth < 1:
        raise ValueError("edge_line_depth must be at least one")
    if minimum_repeated_pages < 2:
        raise ValueError("minimum_repeated_pages must be at least two")
    if not 0 < repeated_page_ratio <= 1:
        raise ValueError("repeated_page_ratio must be greater than zero and at most one")

    prepared_pages = [_prepare_page(page) for page in document.pages]
    repeated_headers, repeated_footers = _repeated_edge_keys(
        prepared_pages,
        edge_line_depth=edge_line_depth,
        minimum_repeated_pages=minimum_repeated_pages,
        repeated_page_ratio=repeated_page_ratio,
    )

    normalized_pages: list[ParsedPage] = []
    total_removed = 0
    total_controls = 0
    for page, lines, removed_controls in prepared_pages:
        total_controls += removed_controls
        normalized_lines, removed_count = _remove_repeated_edges(
            lines,
            repeated_headers=repeated_headers,
            repeated_footers=repeated_footers,
            edge_line_depth=edge_line_depth,
        )
        total_removed += removed_count
        provenance = _with_normalization_provenance(
            page.provenance,
            removed_count,
            removed_controls,
        )
        normalized_pages.append(
            ParsedPage(
                page_number=page.page_number,
                markdown=_join_normalized_lines(normalized_lines),
                provenance=provenance,
            )
        )

    report = NormalizationReport(
        page_count=len(document.pages),
        removed_repeated_edge_lines=total_removed,
        repeated_edge_line_keys=tuple(sorted(repeated_headers | repeated_footers)),
        removed_control_characters=total_controls,
    )
    return NormalizedDocument(
        document=ParsedDocument(
            source_filename=document.source_filename,
            media_type=document.media_type,
            document_format=document.document_format,
            parser_name=document.parser_name,
            parser_version=document.parser_version,
            pages=tuple(normalized_pages),
        ),
        report=report,
    )


def _prepare_page(page: ParsedPage) -> tuple[ParsedPage, list[str], int]:
    normalized = unicodedata.normalize("NFKC", page.markdown)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    removed_controls = len(_CONTROL_CHARACTERS.findall(normalized))
    normalized = _CONTROL_CHARACTERS.sub("", normalized)
    lines = [line.rstrip() for line in normalized.split("\n")]
    return page, lines, removed_controls


def _repeated_edge_keys(
    prepared_pages: list[tuple[ParsedPage, list[str], int]],
    *,
    edge_line_depth: int,
    minimum_repeated_pages: int,
    repeated_page_ratio: float,
) -> tuple[set[str], set[str]]:
    if len(prepared_pages) < minimum_repeated_pages:
        return set(), set()

    header_pages: dict[str, set[int]] = {}
    footer_pages: dict[str, set[int]] = {}
    for page_index, (_, lines, _) in enumerate(prepared_pages):
        nonempty_indices = [index for index, line in enumerate(lines) if line.strip()]
        for index in nonempty_indices[:edge_line_depth]:
            key = _edge_key(lines[index])
            if key:
                header_pages.setdefault(key, set()).add(page_index)
        for index in nonempty_indices[-edge_line_depth:]:
            key = _edge_key(lines[index])
            if key:
                footer_pages.setdefault(key, set()).add(page_index)

    page_count = len(prepared_pages)

    def repeated(keys: dict[str, set[int]]) -> set[str]:
        return {
            key
            for key, page_indexes in keys.items()
            if len(page_indexes) >= minimum_repeated_pages
            and len(page_indexes) / page_count >= repeated_page_ratio
        }

    return repeated(header_pages), repeated(footer_pages)


def _remove_repeated_edges(
    lines: list[str],
    *,
    repeated_headers: set[str],
    repeated_footers: set[str],
    edge_line_depth: int,
) -> tuple[list[str], int]:
    nonempty_indices = [index for index, line in enumerate(lines) if line.strip()]
    header_indices = set(nonempty_indices[:edge_line_depth])
    footer_indices = set(nonempty_indices[-edge_line_depth:])
    kept: list[str] = []
    removed_count = 0
    for index, line in enumerate(lines):
        key = _edge_key(line)
        is_repeated_header = index in header_indices and key in repeated_headers
        is_repeated_footer = index in footer_indices and key in repeated_footers
        if is_repeated_header or is_repeated_footer:
            removed_count += 1
            continue
        kept.append(line)
    return kept, removed_count


def _edge_key(line: str) -> str:
    stripped = _LEADING_MARKUP.sub("", line.strip()).casefold()
    stripped = _PAGE_NUMBERS.sub("<page>", stripped)
    return _WHITESPACE.sub(" ", stripped).strip()


def _join_normalized_lines(lines: list[str]) -> str:
    value = "\n".join(lines).strip()
    return _BLANK_LINES.sub("\n\n", value)


def _with_normalization_provenance(
    provenance: JsonObject,
    removed_repeated_lines: int,
    removed_control_characters: int,
) -> JsonObject:
    result = dict(provenance)
    result["normalization"] = {
        "removed_repeated_edge_lines": removed_repeated_lines,
        "removed_control_characters": removed_control_characters,
    }
    return result
