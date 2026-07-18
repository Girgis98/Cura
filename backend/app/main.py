from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.router import api_router, root_router
from app.core.config import get_settings
from app.core.logging import configure_logging, safe_error_fields
from app.core.request_context import (
    InMemoryRateLimitMiddleware,
    RequestContextMiddleware,
    RequestLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.session import engine
from app.observability.tracing import configure_tracing, flush_tracing, instrument_application

settings = get_settings()
configure_logging(service_name=settings.otel_service_name, environment=settings.environment)
configure_tracing(settings)
logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logger.info("app.started", environment=settings.environment)
    try:
        yield
    finally:
        flush_tracing()
        engine.dispose()
        logger.info("app.stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs" if settings.is_development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_development else None,
        lifespan=lifespan,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.parsed_allowed_hosts)
    app.add_middleware(RequestLimitMiddleware, settings=settings)
    app.add_middleware(
        InMemoryRateLimitMiddleware,
        requests_per_minute=settings.rate_limit_requests_per_minute,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)
    # Keep CORS outermost so browser clients also receive the CORS headers on
    # responses produced by rate limiting, request-size validation, or other
    # security middleware.  Without this ordering a legitimate 429/413 is
    # surfaced as a misleading browser "CORS error" and the UI cannot show
    # the actual service response.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Trace-ID"],
    )
    app.include_router(root_router)
    app.include_router(api_router)
    instrument_application(app, engine=engine, settings=settings)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request,
        __: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_: Request, error: Exception) -> JSONResponse:
        logger.error("http.unhandled_error", **safe_error_fields(error))
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
