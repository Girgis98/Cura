from __future__ import annotations

import re
from collections.abc import Sequence

import pytest
from app.core.config import get_settings
from app.core.logging import redact_log_event
from app.observability.metrics import ACTIVE_STREAMS, active_stream, record_llm_request
from app.observability.tracing import (
    PrivacyPreservingSpanExporter,
    application_stage_span,
    configure_tracing,
    current_trace_id,
    sanitize_stage_attributes,
)
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult


def test_redaction_preserves_safe_counts_and_removes_nested_sensitive_values() -> None:
    redacted = redact_log_event(
        {
            "password": "not-a-loggable-value",
            "apiKey": "not-a-loggable-value",
            "message_preview": "not-a-loggable-value",
            "answer": "not-a-loggable-value",
            "retrieved_context": "not-a-loggable-value",
            "metadata_json": {"document_title": "not-a-loggable-value"},
            "token_count": 42,
            "user_id_hash": "safe-hash",
            "nested": {"email": "patient@example.test", "duration_ms": 3},
        }
    )

    assert redacted["password"] == "[REDACTED]"
    assert redacted["apiKey"] == "[REDACTED]"
    assert redacted["message_preview"] == "[REDACTED]"
    assert redacted["answer"] == "[REDACTED]"
    assert redacted["retrieved_context"] == "[REDACTED]"
    assert redacted["metadata_json"] == "[REDACTED]"
    assert redacted["token_count"] == 42
    assert redacted["user_id_hash"] == "safe-hash"
    assert redacted["nested"] == {"email": "[REDACTED]", "duration_ms": 3}


def test_request_context_returns_safe_request_and_trace_correlation_headers(
    client: TestClient,
) -> None:
    response = client.get(
        "/health/live",
        headers={
            "Origin": "http://localhost:3000",
            "X-Request-ID": "correlation.test-1",
        },
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "correlation.test-1"
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Trace-ID"])
    assert response.headers["access-control-expose-headers"] == "X-Request-ID, X-Trace-ID"


def test_metrics_endpoint_exposes_operational_metrics_and_http_instrumentation(
    client: TestClient,
) -> None:
    before = _sample_value(
        ACTIVE_STREAMS,
        sample_name="active_streams",
        labels={},
    )
    with active_stream():
        assert _sample_value(ACTIVE_STREAMS, sample_name="active_streams", labels={}) == before + 1
    assert _sample_value(ACTIVE_STREAMS, sample_name="active_streams", labels={}) == before

    record_llm_request(
        provider="ollama",
        model="demo-model",
        outcome="success",
        duration_seconds=0.1,
        input_tokens=5,
        output_tokens=3,
    )
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "http_requests_total" in response.text
    assert "llm_requests_total" in response.text
    assert 'provider="ollama"' in response.text
    assert "retrieval_duration_seconds" in response.text
    assert "handoff_requests_total" in response.text
    assert "ingestion_duration_seconds" in response.text


def test_current_trace_id_uses_the_active_opentelemetry_span() -> None:
    configure_tracing(get_settings())
    tracer = trace.get_tracer("cura.tests.observability")

    with tracer.start_as_current_span("observability-test") as span:
        expected = f"{span.get_span_context().trace_id:032x}"
        assert current_trace_id() == expected


def test_application_stage_attributes_fail_closed_and_stage_names_are_stable() -> None:
    attributes = sanitize_stage_attributes(
        {
            "cura.provider": "ollama",
            "cura.candidate_count": 4,
            "cura.conversation_id": "must-not-leave-cura",
            "answer": "must-not-leave-cura",
            "cura.evidence_label": "Strong evidence",
        }
    )

    assert attributes == {
        "cura.provider": "ollama",
        "cura.candidate_count": 4,
        "cura.evidence_label": "Strong evidence",
    }
    with pytest.raises(ValueError), application_stage_span("retrieval user question"):
        pass


def test_outgoing_otel_exporter_redacts_unreviewed_attributes_and_resources() -> None:
    capture = _CapturingExporter()
    exporter = PrivacyPreservingSpanExporter(capture)
    raw_span = ReadableSpan(
        name="user supplied span name",
        resource=Resource(
            {
                "service.name": "cura-backend",
                "host.name": "private-host",
            }
        ),
        attributes={
            "cura.provider": "ollama",
            "http.route": "/api/v1/conversations/{id}",
            "answer": "private health content",
            "http.url": "https://private.example/with-sensitive-query",
        },
    )

    assert exporter.export([raw_span]) == SpanExportResult.SUCCESS
    exported = capture.spans[0]
    assert exported.name == "operation"
    assert dict(exported.attributes or {}) == {
        "cura.provider": "ollama",
        "http.route": "/api/v1/conversations/{id}",
    }
    assert dict(exported.resource.attributes) == {"service.name": "cura-backend"}
    assert exported.events == ()


def _sample_value(metric: object, *, sample_name: str, labels: dict[str, str]) -> float:
    collector = metric
    for family in collector.collect():  # type: ignore[union-attr]
        for sample in family.samples:
            if sample.name == sample_name and sample.labels == labels:
                return float(sample.value)
    raise AssertionError(f"Metric sample {sample_name} with labels {labels} is unavailable")


class _CapturingExporter(SpanExporter):
    def __init__(self) -> None:
        self.spans: list[ReadableSpan] = []

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.spans = list(spans)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None
