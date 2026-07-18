"""Low-cardinality Prometheus metrics and safe recording helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Completed HTTP requests.",
    ("method", "route", "status_code"),
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "End-to-end HTTP request duration.",
    ("method", "route", "status_code"),
)
ACTIVE_STREAMS = Gauge("active_streams", "Currently active response streams.")

LLM_REQUESTS_TOTAL = Counter(
    "llm_requests_total",
    "Generation and model requests.",
    ("provider", "model", "outcome"),
)
LLM_REQUEST_DURATION_SECONDS = Histogram(
    "llm_request_duration_seconds",
    "Generation and model request duration.",
    ("provider", "model", "outcome"),
)
LLM_TIME_TO_FIRST_TOKEN_SECONDS = Histogram(
    "llm_time_to_first_token_seconds",
    "Time from model invocation to first emitted token.",
    ("provider", "model"),
)
LLM_INPUT_TOKENS_TOTAL = Counter(
    "llm_input_tokens_total",
    "Input tokens reported by providers.",
    ("provider", "model"),
)
LLM_OUTPUT_TOKENS_TOTAL = Counter(
    "llm_output_tokens_total",
    "Output tokens reported by providers.",
    ("provider", "model"),
)
LLM_ESTIMATED_COST_TOTAL = Counter(
    "llm_estimated_cost_total",
    "Estimated provider cost in the configured billing currency.",
    ("provider", "model"),
)

PROVIDER_ERRORS_TOTAL = Counter(
    "provider_errors_total",
    "Normalized provider errors.",
    ("provider", "error_code"),
)
PROVIDER_FALLBACKS_TOTAL = Counter(
    "provider_fallbacks_total",
    "Explicitly allowed provider fallbacks.",
    ("from_provider", "to_provider"),
)
PROVIDER_VALIDATION_FAILURES_TOTAL = Counter(
    "provider_validation_failures_total",
    "Provider connection or model validation failures.",
    ("provider", "error_code"),
)
PROVIDER_CONNECTION_HEALTH = Gauge(
    "provider_connection_health",
    "Last observed provider connection health: one is healthy, zero is unhealthy.",
    ("provider",),
)

RETRIEVAL_DURATION_SECONDS = Histogram(
    "retrieval_duration_seconds",
    "Hybrid retrieval duration.",
    ("stage",),
)
RETRIEVAL_EMPTY_RESULTS_TOTAL = Counter(
    "retrieval_empty_results_total",
    "Retrieval requests with no usable candidates.",
    ("stage",),
)
RETRIEVAL_CANDIDATES_TOTAL = Counter(
    "retrieval_candidates_total",
    "Retrieved candidate chunks.",
    ("stage",),
)
CITATION_VALIDATION_FAILURES_TOTAL = Counter(
    "citation_validation_failures_total",
    "Backend citation-validation failures.",
    ("reason",),
)
RERANKER_SKIPPED_TOTAL = Counter(
    "reranker_skipped_total",
    "Requests where RRF ordering was used without reranking.",
    ("reason",),
)

HANDOFF_REQUESTS_TOTAL = Counter(
    "handoff_requests_total",
    "Requested human handoffs.",
    ("reason",),
)
HANDOFF_WAIT_DURATION_SECONDS = Histogram(
    "handoff_wait_duration_seconds",
    "Time a conversation waited before a human claim.",
)
HANDOFF_ACTIVE = Gauge("handoff_active", "Conversations currently owned by a human agent.")

SAFETY_ESCALATIONS_TOTAL = Counter(
    "safety_escalations_total",
    "Deterministic safety escalations.",
    ("category",),
)
PROMPT_INJECTION_EVENTS_TOTAL = Counter(
    "prompt_injection_events_total",
    "Prompt-injection signals detected in user or document content.",
    ("source", "risk"),
)

INGESTION_DURATION_SECONDS = Histogram(
    "ingestion_duration_seconds",
    "Document ingestion duration.",
    ("format", "outcome"),
)
INGESTION_FAILURES_TOTAL = Counter(
    "ingestion_failures_total",
    "Document ingestion failures.",
    ("format", "error_code"),
)
DOCUMENTS_INDEXED_TOTAL = Counter(
    "documents_indexed_total",
    "Documents successfully indexed.",
    ("format",),
)

LOCAL_TOKENS_PER_SECOND = Gauge(
    "local_tokens_per_second",
    "Observed local-model generation throughput.",
    ("provider", "model"),
)
LOCAL_MODEL_LOAD_SECONDS = Histogram(
    "local_model_load_seconds",
    "Local model load duration.",
    ("provider", "model"),
)
LOCAL_QUEUE_DEPTH = Gauge(
    "local_queue_depth",
    "Local inference queue depth.",
    ("provider",),
)
LOCAL_ACTIVE_REQUESTS = Gauge(
    "local_active_requests",
    "Active local inference requests.",
    ("provider",),
)
GPU_MEMORY_USED_BYTES = Gauge(
    "gpu_memory_used_bytes",
    "GPU memory reported by a local inference service.",
    ("provider",),
)


def observe_http_request(
    *,
    method: str,
    route: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    """Record a request with route templates rather than potentially sensitive URLs."""

    labels = {
        "method": _label(method),
        "route": _label(route),
        "status_code": str(status_code),
    }
    HTTP_REQUESTS_TOTAL.labels(**labels).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(**labels).observe(max(0.0, duration_seconds))


@contextmanager
def active_stream() -> Iterator[None]:
    """Track a stream lifetime without retaining conversation or patient identifiers."""

    ACTIVE_STREAMS.inc()
    try:
        yield
    finally:
        ACTIVE_STREAMS.dec()


def record_llm_request(
    *,
    provider: str | None,
    model: str | None,
    outcome: str,
    duration_seconds: float,
    time_to_first_token_seconds: float | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    estimated_cost: float | None = None,
) -> None:
    """Record provider metadata and aggregate usage, never prompt or response content."""

    labels = {"provider": _label(provider), "model": _label(model), "outcome": _label(outcome)}
    LLM_REQUESTS_TOTAL.labels(**labels).inc()
    LLM_REQUEST_DURATION_SECONDS.labels(**labels).observe(max(0.0, duration_seconds))
    provider_model_labels = {"provider": labels["provider"], "model": labels["model"]}
    if time_to_first_token_seconds is not None:
        LLM_TIME_TO_FIRST_TOKEN_SECONDS.labels(**provider_model_labels).observe(
            max(0.0, time_to_first_token_seconds)
        )
    if input_tokens is not None:
        LLM_INPUT_TOKENS_TOTAL.labels(**provider_model_labels).inc(max(0, input_tokens))
    if output_tokens is not None:
        LLM_OUTPUT_TOKENS_TOTAL.labels(**provider_model_labels).inc(max(0, output_tokens))
    if estimated_cost is not None:
        LLM_ESTIMATED_COST_TOTAL.labels(**provider_model_labels).inc(max(0.0, estimated_cost))


def record_provider_error(*, provider: str | None, error_code: str) -> None:
    PROVIDER_ERRORS_TOTAL.labels(provider=_label(provider), error_code=_label(error_code)).inc()


def record_provider_fallback(*, from_provider: str | None, to_provider: str | None) -> None:
    PROVIDER_FALLBACKS_TOTAL.labels(
        from_provider=_label(from_provider),
        to_provider=_label(to_provider),
    ).inc()


def record_provider_validation_failure(*, provider: str | None, error_code: str) -> None:
    PROVIDER_VALIDATION_FAILURES_TOTAL.labels(
        provider=_label(provider),
        error_code=_label(error_code),
    ).inc()


def set_provider_connection_health(*, provider: str | None, is_healthy: bool) -> None:
    PROVIDER_CONNECTION_HEALTH.labels(provider=_label(provider)).set(1 if is_healthy else 0)


def record_retrieval(
    *,
    stage: str,
    duration_seconds: float,
    candidate_count: int,
    empty: bool = False,
) -> None:
    labels = {"stage": _label(stage)}
    RETRIEVAL_DURATION_SECONDS.labels(**labels).observe(max(0.0, duration_seconds))
    RETRIEVAL_CANDIDATES_TOTAL.labels(**labels).inc(max(0, candidate_count))
    if empty:
        RETRIEVAL_EMPTY_RESULTS_TOTAL.labels(**labels).inc()


def record_citation_validation_failure(*, reason: str) -> None:
    CITATION_VALIDATION_FAILURES_TOTAL.labels(reason=_label(reason)).inc()


def record_reranker_skipped(*, reason: str) -> None:
    RERANKER_SKIPPED_TOTAL.labels(reason=_label(reason)).inc()


def record_handoff_request(*, reason: str) -> None:
    HANDOFF_REQUESTS_TOTAL.labels(reason=_label(reason)).inc()


def observe_handoff_wait(*, duration_seconds: float) -> None:
    HANDOFF_WAIT_DURATION_SECONDS.observe(max(0.0, duration_seconds))


def set_handoff_active(*, count: int) -> None:
    HANDOFF_ACTIVE.set(max(0, count))


def record_safety_escalation(*, category: str) -> None:
    SAFETY_ESCALATIONS_TOTAL.labels(category=_label(category)).inc()


def record_prompt_injection(*, source: str, risk: str) -> None:
    PROMPT_INJECTION_EVENTS_TOTAL.labels(source=_label(source), risk=_label(risk)).inc()


def record_ingestion(
    *,
    document_format: str,
    outcome: str,
    duration_seconds: float,
    error_code: str | None = None,
) -> None:
    format_label = _label(document_format)
    outcome_label = _label(outcome)
    INGESTION_DURATION_SECONDS.labels(format=format_label, outcome=outcome_label).observe(
        max(0.0, duration_seconds)
    )
    if outcome_label == "success":
        DOCUMENTS_INDEXED_TOTAL.labels(format=format_label).inc()
    elif error_code is not None:
        INGESTION_FAILURES_TOTAL.labels(
            format=format_label,
            error_code=_label(error_code),
        ).inc()


def record_local_runtime(
    *,
    provider: str | None,
    model: str | None,
    tokens_per_second: float | None = None,
    model_load_seconds: float | None = None,
    queue_depth: int | None = None,
    active_requests: int | None = None,
    gpu_memory_used_bytes: int | None = None,
) -> None:
    provider_label = _label(provider)
    provider_model_labels = {"provider": provider_label, "model": _label(model)}
    if tokens_per_second is not None:
        LOCAL_TOKENS_PER_SECOND.labels(**provider_model_labels).set(max(0.0, tokens_per_second))
    if model_load_seconds is not None:
        LOCAL_MODEL_LOAD_SECONDS.labels(**provider_model_labels).observe(
            max(0.0, model_load_seconds)
        )
    if queue_depth is not None:
        LOCAL_QUEUE_DEPTH.labels(provider=provider_label).set(max(0, queue_depth))
    if active_requests is not None:
        LOCAL_ACTIVE_REQUESTS.labels(provider=provider_label).set(max(0, active_requests))
    if gpu_memory_used_bytes is not None:
        GPU_MEMORY_USED_BYTES.labels(provider=provider_label).set(max(0, gpu_memory_used_bytes))


def _label(value: str | None) -> str:
    """Bound metric-label cardinality and avoid accidental multiline output."""

    if not value:
        return "unknown"
    collapsed = " ".join(value.split())
    return collapsed[:100] or "unknown"
