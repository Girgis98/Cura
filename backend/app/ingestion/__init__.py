"""Pure document-processing primitives used by the durable ingestion worker.

This package deliberately has no database, HTTP, storage, or configuration
dependencies.  It turns a trusted local file path into immutable parse records,
normalizes the extracted text, creates provenance-aware chunks, and reports
potentially hostile instructions found in source material.
"""

from app.ingestion.chunking import chunk_document, count_tokens
from app.ingestion.normalization import normalize_document
from app.ingestion.parsers import (
    DocumentParseError,
    UnsupportedDocumentTypeError,
    parse_document,
    resolve_document_format,
)
from app.ingestion.scanner import scan_document, scan_text
from app.ingestion.types import (
    DocumentFormat,
    IngestionChunk,
    InjectionFinding,
    InjectionRisk,
    InjectionScanResult,
    NormalizationReport,
    NormalizedDocument,
    ParsedDocument,
    ParsedPage,
)

__all__ = [
    "DocumentFormat",
    "DocumentParseError",
    "IngestionChunk",
    "InjectionFinding",
    "InjectionRisk",
    "InjectionScanResult",
    "NormalizationReport",
    "NormalizedDocument",
    "ParsedDocument",
    "ParsedPage",
    "UnsupportedDocumentTypeError",
    "chunk_document",
    "count_tokens",
    "normalize_document",
    "parse_document",
    "resolve_document_format",
    "scan_document",
    "scan_text",
]
