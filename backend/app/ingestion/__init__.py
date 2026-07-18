"""Public pure document-processing primitives.

The package export surface deliberately contains only parser, normalization,
chunking, and scanning primitives. Durable database-backed worker use cases
remain in their explicit internal modules rather than leaking through this
feature-level public interface.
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
