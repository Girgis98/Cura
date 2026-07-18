from __future__ import annotations

import re
import threading
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from app.core.config import Settings
from app.core.logging import safe_error_fields
from app.observability.metrics import observe_http_request
from app.observability.tracing import current_trace_id

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a safe request identifier and emit one redacted event per request."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID", "")
        if not _SAFE_REQUEST_ID.fullmatch(request_id):
            request_id = uuid4().hex
        trace_id = current_trace_id()

        request.state.request_id = request_id
        request.state.trace_id = trace_id
        structlog.contextvars.bind_contextvars(request_id=request_id, trace_id=trace_id)
        started_at = time.perf_counter()
        logger = structlog.get_logger()
        try:
            response = await call_next(request)
        except Exception as error:
            duration_seconds = time.perf_counter() - started_at
            route = _route_template(request)
            observe_http_request(
                method=request.method,
                route=route,
                status_code=500,
                duration_seconds=duration_seconds,
            )
            logger.error(
                "http.request_failed",
                method=request.method,
                route=route,
                duration_ms=round(duration_seconds * 1_000, 2),
                **safe_error_fields(error),
            )
            raise
        else:
            duration_seconds = time.perf_counter() - started_at
            route = _route_template(request)
            observe_http_request(
                method=request.method,
                route=route,
                status_code=response.status_code,
                duration_seconds=duration_seconds,
            )
            logger.info(
                "http.request_completed",
                method=request.method,
                route=route,
                status_code=response.status_code,
                duration_ms=round(duration_seconds * 1_000, 2),
            )
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Trace-ID"] = trace_id
            return response
        finally:
            structlog.contextvars.clear_contextvars()


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


class RequestLimitMiddleware(BaseHTTPMiddleware):
    """Reject unexpectedly large requests before parsing any body."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        super().__init__(app)
        self.max_request_bytes = settings.max_request_bytes
        self.max_upload_bytes = settings.max_upload_bytes

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        limit = (
            self.max_upload_bytes
            if request.url.path.rstrip("/").endswith("/documents")
            else self.max_request_bytes
        )
        content_length = request.headers.get("content-length")
        if content_length is not None and content_length.isdigit() and int(content_length) > limit:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request body is too large"},
            )
        # A peer can omit Content-Length (for example, chunked multipart
        # uploads), so enforce the selected limit while reading those request
        # bodies too. Storing the bounded body lets downstream FastAPI parsers
        # consume it normally without trusting the header.
        if content_length is None and request.method in {"POST", "PUT", "PATCH"}:
            parts: list[bytes] = []
            total = 0
            async for part in request.stream():
                total += len(part)
                if total > limit:
                    return JSONResponse(
                        status_code=413,
                        content={"detail": "Request body is too large"},
                    )
                parts.append(part)
            request._body = b"".join(parts)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply low-risk headers appropriate for an API that handles health content."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


class InMemoryRateLimitMiddleware(BaseHTTPMiddleware):
    """Single-process fixed-window limiter for the Compose MVP.

    It deliberately does not claim distributed enforcement. A multi-replica
    deployment must replace it with a shared gateway or rate-limit service.
    """

    def __init__(self, app: ASGIApp, *, requests_per_minute: int) -> None:
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        self._buckets: dict[tuple[int, str], int] = {}
        self._lock = threading.Lock()

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path.startswith("/health") or request.url.path == "/metrics":
            return await call_next(request)
        client = request.client.host if request.client else "unknown"
        window = int(time.time() // 60)
        key = (window, client)
        with self._lock:
            self._buckets = {
                existing_key: count
                for existing_key, count in self._buckets.items()
                if existing_key[0] >= window - 1
            }
            count = self._buckets.get(key, 0) + 1
            self._buckets[key] = count
        if count > self.requests_per_minute:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests"},
                headers={"Retry-After": "60"},
            )
        return await call_next(request)
