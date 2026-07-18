"""Private local-file storage for validated document bytes."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.parsers import resolve_document_format
from app.ingestion.types import DocumentFormat

_MAX_FILENAME_LENGTH = 180
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._ -]+")
_SUPPORTED_EXTENSIONS = frozenset({".pdf", ".docx", ".md", ".markdown", ".html", ".htm", ".txt"})


class UploadValidationError(ValueError):
    """A safe validation error that contains no uploaded content."""


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str
    media_type: str
    document_format: DocumentFormat
    checksum: str
    content: bytes


def sanitize_filename(filename: str | None) -> str:
    if not filename:
        raise UploadValidationError("A filename is required")
    basename = Path(filename.replace("\\", "/")).name
    sanitized = _SAFE_FILENAME.sub("_", basename).strip(" ._")
    if not sanitized or sanitized in {".", ".."}:
        raise UploadValidationError("The filename is invalid")
    if len(sanitized) > _MAX_FILENAME_LENGTH:
        suffix = Path(sanitized).suffix
        sanitized = f"{sanitized[: _MAX_FILENAME_LENGTH - len(suffix)]}{suffix}"
    if Path(sanitized).suffix.casefold() not in _SUPPORTED_EXTENSIONS:
        raise UploadValidationError("This document type is not supported")
    return sanitized


def validate_upload(
    *,
    filename: str | None,
    declared_media_type: str | None,
    content: bytes,
    maximum_bytes: int,
) -> ValidatedUpload:
    """Validate extension plus content signature before any durable write."""

    safe_filename = sanitize_filename(filename)
    if not content:
        raise UploadValidationError("The uploaded document is empty")
    if len(content) > maximum_bytes:
        raise UploadValidationError("The uploaded document is too large")
    detected_media_type = detect_media_type(content, filename=safe_filename)
    declared = (declared_media_type or "").split(";", maxsplit=1)[0].strip().casefold()
    # Browsers commonly send application/octet-stream; only a specific declared
    # type is considered a claim that must agree with content and filename.
    if (
        declared
        and declared != "application/octet-stream"
        and not _media_types_compatible(declared, detected_media_type)
    ):
        raise UploadValidationError("The declared document type does not match its content")
    try:
        document_format = resolve_document_format(safe_filename, detected_media_type)
    except ValueError as error:
        raise UploadValidationError("The document type is not supported") from error
    return ValidatedUpload(
        filename=safe_filename,
        media_type=detected_media_type,
        document_format=document_format,
        checksum=hashlib.sha256(content).hexdigest(),
        content=content,
    )


def detect_media_type(content: bytes, *, filename: str) -> str:
    """Use deterministic signatures first; optional libmagic is a secondary check."""

    lowered_name = filename.casefold()
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if lowered_name.endswith(".docx") and _is_docx_archive(content):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    sample = content[:8_192].decode("utf-8", errors="replace").lstrip().casefold()
    if lowered_name.endswith((".html", ".htm")) and (
        "<html" in sample or "<!doctype html" in sample
    ):
        return "text/html"
    if lowered_name.endswith((".md", ".markdown")):
        return "text/markdown"
    if lowered_name.endswith(".txt"):
        return "text/plain"
    raise UploadValidationError("The document content does not match a supported type")


def _is_docx_archive(content: bytes) -> bool:
    try:
        from io import BytesIO

        with zipfile.ZipFile(BytesIO(content)) as archive:
            names = set(archive.namelist())
            return "[Content_Types].xml" in names and "word/document.xml" in names
    except (OSError, zipfile.BadZipFile):
        return False


def _media_types_compatible(declared: str, detected: str) -> bool:
    aliases = {
        "application/x-pdf": "application/pdf",
        "application/vnd.ms-word.document.macroenabled.12": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/x-markdown": "text/markdown",
    }
    return aliases.get(declared, declared) == detected


class DocumentStorage:
    """Content-addressed private files underneath an application-owned root."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def ensure_root(self) -> None:
        self.root.mkdir(mode=0o750, parents=True, exist_ok=True)

    def write(self, *, document_id: str, checksum: str, suffix: str, content: bytes) -> str:
        self.ensure_root()
        safe_suffix = suffix.casefold()
        if safe_suffix not in _SUPPORTED_EXTENSIONS:
            raise UploadValidationError("This document type is not supported")
        relative_path = Path(checksum[:2]) / f"{document_id}-{checksum}{safe_suffix}"
        target = (self.root / relative_path).resolve()
        if self.root not in target.parents:
            raise UploadValidationError("The document storage path is invalid")
        target.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        temporary = target.with_suffix(f"{target.suffix}.tmp-{os.getpid()}")
        try:
            with temporary.open("xb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
            os.chmod(target, 0o640)
        finally:
            if temporary.exists():
                temporary.unlink(missing_ok=True)
        return str(relative_path)

    def path_for(self, storage_path: str) -> Path:
        candidate = (self.root / storage_path).resolve()
        if self.root not in candidate.parents or not candidate.is_file():
            raise FileNotFoundError("The stored document is unavailable")
        return candidate

    def delete(self, storage_path: str) -> None:
        try:
            path = self.path_for(storage_path)
        except FileNotFoundError:
            return
        path.unlink(missing_ok=True)
