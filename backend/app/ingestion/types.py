"""Dependency-free value objects shared by ingestion primitives."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeAlias

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]


class DocumentFormat(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    MARKDOWN = "markdown"
    HTML = "html"
    TEXT = "text"


@dataclass(frozen=True, slots=True)
class ParsedPage:
    """One source page or a page-equivalent section from an uploaded file."""

    page_number: int | None
    markdown: str
    provenance: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """Parser output before normalization or persistence."""

    source_filename: str
    media_type: str
    document_format: DocumentFormat
    parser_name: str
    parser_version: str | None
    pages: tuple[ParsedPage, ...]


@dataclass(frozen=True, slots=True)
class NormalizationReport:
    """Safe, content-light diagnostics from text normalization."""

    page_count: int
    removed_repeated_edge_lines: int
    repeated_edge_line_keys: tuple[str, ...]
    removed_control_characters: int


@dataclass(frozen=True, slots=True)
class NormalizedDocument:
    """Normalized parser output plus the diagnostic report used by admin UI."""

    document: ParsedDocument
    report: NormalizationReport


@dataclass(frozen=True, slots=True)
class IngestionChunk:
    """A bounded, provenance-preserving unit ready for embedding and storage."""

    chunk_index: int
    content: str
    page_number: int | None
    page_end: int | None
    section_title: str | None
    chunk_type: str
    token_count: int
    content_checksum: str
    metadata: JsonObject = field(default_factory=dict)


class InjectionRisk(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class InjectionFinding:
    """A location and rule identifier, intentionally without matched source text."""

    rule_id: str
    severity: int
    start: int
    end: int
    page_number: int | None = None


@dataclass(frozen=True, slots=True)
class InjectionScanResult:
    risk: InjectionRisk
    score: int
    findings: tuple[InjectionFinding, ...]
