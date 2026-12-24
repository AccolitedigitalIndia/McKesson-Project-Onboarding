"""Application factory.

Internal-only service: nothing here is called by a browser. The customer API
(`apps/mckesson-onboard-bff-customer`) sends each uploaded file here, over the private network,
with `X-API-Key`. This service passes it to ClamAV and returns the verdict.

Startup order (lifespan): load Settings, configure logging, create the clamd client.
clamd is not contacted at start-up; `/health` reports 503 until it answers.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from authz_core import assert_routes_declared
from fastapi import Depends, FastAPI
from mckesson_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)

from app import __version__
from app.authz import build_interceptor
from app.clamd import ClamdClient
from app.config import Settings, get_settings
from app.routes.health import router as health_router
from app.routes.scan import router as scan_router

log = get_logger(__name__)

# Probe paths whose success is not logged (CorrelationMiddleware demotes them to DEBUG).
_QUIET_PATHS = ("/health", "/healthz", "/livez")


def create_app(settings: Settings | None = None, clamd: ClamdClient | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or get_settings()
        # mckesson_logging reads these from the environment (ADR-0005).
        os.environ.setdefault("SERVICE_NAME", resolved.service_name)
        os.environ.setdefault("ENVIRONMENT", resolved.environment)
        os.environ.setdefault("APP_VERSION", __version__)
        os.environ.setdefault(
            "LOG_FORMAT", "console" if resolved.log_format == "pretty" else "json"
        )
        configure_logging(resolved.log_level)
        app.state.settings = resolved
        app.state.clamd = clamd or ClamdClient(
            resolved.clamd_host, resolved.clamd_port, resolved.clamd_timeout_seconds
        )
        log.info("startup", version=__version__, environment=resolved.environment)
        try:
            yield
        finally:
            log.info("shutdown")

    docs = bool(settings and settings.enable_docs) or (
        settings is None and os.environ.get("ENABLE_DOCS", "").strip().lower() == "true"
    )
    app = FastAPI(
        title="Scan Service",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(CorrelationMiddleware, quiet_paths=_QUIET_PATHS)
    register_access_denied_handler(app)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set

    # Deny by default: the interceptor runs before every route and refuses one that declared
    # nothing. It is added before any route, because a router copies the app's dependencies.
    app.router.dependencies.append(Depends(build_interceptor()))
    app.include_router(health_router)
    app.include_router(scan_router)
    assert_routes_declared(app, docs_ok=docs)
    return app


app = create_app()
