from __future__ import annotations

import hashlib
import logging
import re
import sys
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any

import structlog

_REDACTED = "[REDACTED]"
_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "api_key",
        "answer",
        "authorization",
        "body",
        "content",
        "context",
        "credential",
        "credential_ciphertext",
        "document_title",
        "email",
        "excerpt",
        "filename",
        "headers",
        "message",
        "metadata",
        "metadata_json",
        "name",
        "password",
        "password_hash",
        "payload",
        "phone",
        "prompt",
        "query",
        "raw_message",
        "raw_prompt",
        "response",
        "retrieved_context",
        "retrieved_content",
        "secret",
        "source_filename",
        "text",
        "token",
        "title",
    }
)
_SENSITIVE_SUFFIXES = ("_api_key", "_credential", "_password", "_secret", "_token")
_SENSITIVE_COMPACT_NAMES = frozenset(
    {
        "apikey",
        "authorization",
        "credential",
        "email",
        "password",
        "phone",
        "secret",
        "token",
    }
)
_FIELD_NORMALIZER = re.compile(r"[^a-z0-9]+")


def configure_logging(
    *, service_name: str = "cura-backend", environment: str = "development"
) -> None:
    """Configure JSON event logs without request bodies, tokens, or secrets."""

    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=logging.INFO)
    # httpx logs complete URLs at INFO.  Keep application telemetry structured
    # and avoid leaking query-string data through a third-party logger.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _static_context_processor(service_name=service_name, environment=environment),
            redact_sensitive_fields,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def redact_log_event(event_dict: Mapping[str, Any]) -> dict[str, Any]:
    """Return a recursively redacted copy suitable for tests and custom log sinks."""

    return {str(key): _redact_value(str(key), value) for key, value in event_dict.items()}


def redact_sensitive_fields(
    _: Any,
    __: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Structlog processor that prevents accidental sensitive fields reaching JSON logs."""

    return redact_log_event(event_dict)


def _static_context_processor(
    *,
    service_name: str,
    environment: str,
) -> Callable[[Any, str, MutableMapping[str, Any]], MutableMapping[str, Any]]:
    def add_static_context(
        _: Any,
        __: str,
        event_dict: MutableMapping[str, Any],
    ) -> MutableMapping[str, Any]:
        event_dict.setdefault("service", service_name)
        event_dict.setdefault("environment", environment)
        return event_dict

    return add_static_context


def _redact_value(key: str, value: Any) -> Any:
    if _is_sensitive_key(key):
        return _REDACTED
    if isinstance(value, Mapping):
        return redact_log_event(value)
    if isinstance(value, list):
        return [_redact_value(key, item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(key, item) for item in value)
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = _FIELD_NORMALIZER.sub("_", key.casefold()).strip("_")
    if normalized in _SENSITIVE_FIELD_NAMES:
        return True
    compact = normalized.replace("_", "")
    if compact in _SENSITIVE_COMPACT_NAMES or normalized.endswith(_SENSITIVE_SUFFIXES):
        return True
    if normalized.startswith(
        ("answer_", "content_", "message_", "prompt_", "query_", "raw_", "response_")
    ):
        return not normalized.endswith(("_count", "_id", "_hash", "_length"))
    return False


def hash_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def safe_error_fields(error: Exception) -> dict[str, Any]:
    return {"error_type": type(error).__name__}
