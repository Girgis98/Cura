"""Privacy-preserving OpenTelemetry and optional Langfuse integration.

Only operational metadata may cross this boundary.  In particular, callers
must use :func:`application_stage_span` instead of setting arbitrary OpenTelemetry
attributes for healthcare workflow stages.  The helper has a small allowlist
and the exporters apply a second, independent filter before data leaves Cura.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from threading import Lock
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from langfuse.types import (
    MaskOtelSpansParams,
    MaskOtelSpansResult,
    OtelSpanIdentifier,
    OtelSpanPatch,
)
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import (
    DEPLOYMENT_ENVIRONMENT,
    SERVICE_NAME,
    SERVICE_VERSION,
    Resource,
)
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from sqlalchemy.engine import Engine

from app.core.config import Settings

_APPLICATION_TRACER_NAME = "cura.application"
_SAFE_STAGE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}(?:\.[a-z][a-z0-9_]{0,39})+$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9 ._:/@=+\-{}]{1,160}$")

# These are deliberately identifiers, small enums, counters, or booleans.  Do
# not add user text, prompt text, document text, un-hashed patient identifiers,
# URLs, request bodies, or provider credentials here.
SAFE_STAGE_ATTRIBUTE_KEYS = frozenset(
    {
        "cura.actual_model",
        "cura.candidate_count",
        "cura.chunk_count",
        "cura.document_format",
        "cura.embedding_index_version",
        "cura.error_category",
        "cura.escalation_result",
        "cura.evidence_label",
        "cura.fallback_used",
        "cura.handoff_state",
        "cura.intent",
        "cura.outcome",
        "cura.policy_result",
        "cura.prompt_version",
        "cura.provider",
        "cura.query_count",
        "cura.reranking_skipped",
        "cura.requested_model",
        "cura.retry_count",
        "cura.retrieval_index_version",
        "cura.runtime_configuration_version",
        "cura.safety_category",
        "cura.selected_chunk_count",
        "cura.token_count",
        "cura.summary_version",
        "cura.summarization_performed",
        "cura.context_window",
    }
)
_SAFE_STAGE_MARKER = "cura.telemetry.safe"
_SAFE_OTLP_ATTRIBUTE_KEYS = SAFE_STAGE_ATTRIBUTE_KEYS | {
    _SAFE_STAGE_MARKER,
    "db.namespace",
    "db.operation.name",
    "db.system.name",
    "error.type",
    "exception.escaped",
    "exception.type",
    "gen_ai.operation.name",
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "http.request.method",
    "http.response.status_code",
    "http.route",
    "network.protocol.version",
}
_SAFE_RESOURCE_ATTRIBUTE_KEYS = {
    DEPLOYMENT_ENVIRONMENT,
    SERVICE_NAME,
    SERVICE_VERSION,
}

_lock = Lock()
_sdk_provider: TracerProvider | None = None
_langfuse_client: Any | None = None
_configured = False
_instrumented_engine_ids: set[int] = set()
_logger = logging.getLogger(__name__)


class ApplicationStageSpan:
    """Narrow writer for a workflow span's reviewed metadata fields."""

    def __init__(self, span: Span) -> None:
        self._span = span

    def set_attributes(self, attributes: Mapping[str, object]) -> None:
        """Add only reviewed, content-free attributes to the active stage span."""

        for key, value in sanitize_stage_attributes(attributes).items():
            self._span.set_attribute(key, value)

    def set_outcome(self, outcome: str) -> None:
        """Record a small normalized outcome enum, not an exception message."""

        self.set_attributes({"cura.outcome": outcome})


@contextmanager
def application_stage_span(
    name: str,
    *,
    attributes: Mapping[str, object] | None = None,
) -> Iterator[ApplicationStageSpan]:
    """Create a safe internal span for an application-owned workflow stage.

    Valid stage names are stable dotted names such as ``retrieval.dense`` or
    ``citation.validate``.  The context manager records only an exception type
    on failure, deliberately omitting exception messages and stack events.
    """

    if not _SAFE_STAGE_NAME.fullmatch(name):
        raise ValueError("Application telemetry stage names must be stable dotted identifiers")
    span_attributes: dict[str, str | bool | int | float] = {
        _SAFE_STAGE_MARKER: True,
        "cura.outcome": "in_progress",
    }
    span_attributes.update(sanitize_stage_attributes(attributes or {}))
    tracer = trace.get_tracer(_APPLICATION_TRACER_NAME)
    with tracer.start_as_current_span(
        name,
        kind=SpanKind.INTERNAL,
        attributes=span_attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        stage_span = ApplicationStageSpan(span)
        try:
            yield stage_span
        except Exception as error:
            stage_span.set_attributes(
                {
                    "cura.error_category": _safe_exception_category(error),
                    "cura.outcome": "error",
                }
            )
            span.set_status(Status(StatusCode.ERROR))
            raise


def sanitize_stage_attributes(
    attributes: Mapping[str, object],
) -> dict[str, str | bool | int | float]:
    """Fail closed for attributes that do not belong in external telemetry."""

    sanitized: dict[str, str | bool | int | float] = {}
    for key, value in attributes.items():
        if key not in SAFE_STAGE_ATTRIBUTE_KEYS:
            continue
        safe_value = _safe_attribute_value(value)
        if safe_value is not None:
            sanitized[key] = safe_value
    return sanitized


class PrivacyPreservingSpanExporter(SpanExporter):
    """Filter every outgoing OTLP span before it reaches a remote endpoint."""

    def __init__(self, delegate: SpanExporter) -> None:
        self._delegate = delegate

    def export(self, spans: Sequence[ReadableSpan]) -> Any:
        return self._delegate.export(tuple(_redact_export_span(span) for span in spans))

    def shutdown(self) -> None:
        self._delegate.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._delegate.force_flush(timeout_millis=timeout_millis)


def configure_tracing(settings: Settings) -> None:
    """Install one process-wide provider and opt-in exporters.

    Header and request/response-body capture stay disabled.  OTLP output goes
    through an exporter-level allowlist.  Langfuse is disabled unless an
    explicit host and credentials are configured; it receives only spans made
    with :func:`application_stage_span`.
    """

    global _configured, _sdk_provider
    with _lock:
        if _configured:
            return
        provider = TracerProvider(
            resource=Resource.create(
                {
                    SERVICE_NAME: settings.otel_service_name,
                    SERVICE_VERSION: "0.1.0",
                    DEPLOYMENT_ENVIRONMENT: settings.environment,
                }
            )
        )
        trace.set_tracer_provider(provider)
        if trace.get_tracer_provider() is provider:
            _sdk_provider = provider
            if settings.otlp_endpoint:
                provider.add_span_processor(
                    BatchSpanProcessor(
                        PrivacyPreservingSpanExporter(
                            OTLPSpanExporter(endpoint=settings.otlp_endpoint)
                        )
                    )
                )
            _configure_langfuse(provider, settings)
        _configured = True


def instrument_application(app: FastAPI, *, engine: Engine, settings: Settings) -> None:
    """Instrument FastAPI and the application SQLAlchemy engine exactly once."""

    configure_tracing(settings)
    if not getattr(app, "_is_instrumented_by_opentelemetry", False):
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls="/health/live,/health/ready,/metrics",
            http_capture_headers_server_request=[],
            http_capture_headers_server_response=[],
        )
    with _lock:
        if id(engine) in _instrumented_engine_ids:
            return
        SQLAlchemyInstrumentor().instrument(engine=engine)
        _instrumented_engine_ids.add(id(engine))


def current_trace_id() -> str:
    """Return the active OpenTelemetry trace identifier or a correlation fallback."""

    span_context = trace.get_current_span().get_span_context()
    if span_context.is_valid:
        return f"{span_context.trace_id:032x}"
    return uuid4().hex


def flush_tracing() -> None:
    """Best-effort flush without shutting down global providers between app lifespans."""

    if _sdk_provider is not None:
        _sdk_provider.force_flush(timeout_millis=500)
    if _langfuse_client is not None:
        try:
            _langfuse_client.flush()
        except Exception as error:  # pragma: no cover - depends on a remote telemetry sink
            _logger.warning("langfuse.flush_failed", extra={"error_type": type(error).__name__})


def _configure_langfuse(provider: TracerProvider, settings: Settings) -> None:
    """Attach Langfuse as a strict opt-in exporter for safe application spans."""

    global _langfuse_client
    if not settings.langfuse_enabled:
        return
    public_key = (
        settings.langfuse_public_key.get_secret_value() if settings.langfuse_public_key else ""
    )
    secret_key = (
        settings.langfuse_secret_key.get_secret_value() if settings.langfuse_secret_key else ""
    )
    if not public_key or not secret_key or not settings.langfuse_host:
        # Settings validation normally prevents this. Keep this defensive guard
        # so a future Settings implementation cannot cause an implicit export.
        _logger.warning("langfuse.disabled_incomplete_configuration")
        return
    try:
        from langfuse import Langfuse

        _langfuse_client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=settings.langfuse_host,
            timeout=settings.langfuse_timeout_seconds,
            environment=settings.environment,
            sample_rate=settings.langfuse_sample_rate,
            tracing_enabled=True,
            mask=_redact_langfuse_sdk_data,
            mask_otel_spans=_redact_langfuse_spans,
            should_export_span=_is_safe_langfuse_span,
            tracer_provider=provider,
        )
    except Exception as error:  # pragma: no cover - import/network configuration boundary
        _langfuse_client = None
        _logger.warning("langfuse.configure_failed", extra={"error_type": type(error).__name__})


def _is_safe_langfuse_span(span: ReadableSpan) -> bool:
    """Langfuse gets only workflow spans created through the safe helper."""

    scope = span.instrumentation_scope
    return bool(
        scope is not None
        and scope.name == _APPLICATION_TRACER_NAME
        and (span.attributes or {}).get(_SAFE_STAGE_MARKER) is True
    )


def _redact_langfuse_sdk_data(*, data: object, **_: object) -> str:
    """Defence in depth if direct Langfuse SDK APIs are used accidentally."""

    del data
    return "[REDACTED]"


def _redact_langfuse_spans(*, params: MaskOtelSpansParams) -> MaskOtelSpansResult:
    """Strip attributes outside Cura's allowlist immediately before export."""

    patches: dict[OtelSpanIdentifier, OtelSpanPatch | None] = {}
    for identifier, span in params.spans.items():
        disallowed = tuple(key for key in span.attributes if key not in _SAFE_OTLP_ATTRIBUTE_KEYS)
        if disallowed:
            patches[identifier] = OtelSpanPatch(
                delete_attributes=disallowed,
                set_attributes={"cura.telemetry.redacted": True},
            )
    return MaskOtelSpansResult(span_patches=patches)


def _redact_export_span(span: ReadableSpan) -> ReadableSpan:
    attributes = {
        key: safe_value
        for key, value in (span.attributes or {}).items()
        if key in _SAFE_OTLP_ATTRIBUTE_KEYS
        and (safe_value := _safe_attribute_value(value)) is not None
    }
    resource_attributes = {
        key: safe_value
        for key, value in span.resource.attributes.items()
        if key in _SAFE_RESOURCE_ATTRIBUTE_KEYS
        and (safe_value := _safe_attribute_value(value)) is not None
    }
    return ReadableSpan(
        name=_safe_export_span_name(span),
        context=span.context,
        parent=span.parent,
        resource=Resource(resource_attributes, schema_url=span.resource.schema_url),
        attributes=attributes,
        events=(),
        links=(),
        kind=span.kind,
        instrumentation_scope=span.instrumentation_scope,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
    )


def _safe_export_span_name(span: ReadableSpan) -> str:
    scope_name = span.instrumentation_scope.name if span.instrumentation_scope else ""
    if scope_name == _APPLICATION_TRACER_NAME and _SAFE_STAGE_NAME.fullmatch(span.name):
        return span.name
    if "fastapi" in scope_name:
        return "http.request"
    if "sqlalchemy" in scope_name:
        return "database.operation"
    if "httpx" in scope_name:
        return "http.client"
    return "operation"


def _safe_attribute_value(value: object) -> str | bool | int | float | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        normalized = " ".join(value.split())
        if _SAFE_VALUE.fullmatch(normalized):
            return normalized
    return None


def _safe_exception_category(error: Exception) -> str:
    category = type(error).__name__
    return category if _SAFE_VALUE.fullmatch(category) else "unknown_error"
