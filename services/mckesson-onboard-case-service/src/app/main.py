from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from audit_core import assert_audited_routes_declared
from authz_core import assert_routes_declared, public
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from mckesson_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    register_access_denied_handler,
)
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.deps import staff_permissions
from app.errors import register_error_handlers
from app.guard import build_interceptor
from app.onboarding_settings_service import utc_now
from app.routes import cases, onboarding_settings

VERSION = "0.1.0"

# ADR-0005: structured, masked logs with the request's correlation id (the shared module reads
# these from the environment).
os.environ.setdefault("SERVICE_NAME", "case-service")
os.environ.setdefault("APP_VERSION", VERSION)
configure_logging()
log = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved)
        app.state.session_factory = build_session_factory(engine)
        try:
            yield
        finally:
            await engine.dispose()

    # The built-in docs routes are open to anyone, so they are off unless asked for.
    docs = resolved.enable_docs
    app = FastAPI(
        title="Case Service",
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.service_tokens = dict(resolved.service_tokens)
    # The onboarding settings routes: the longest a lookup may take when saved, the clock the freeze
    # date is read against, and the permission lookup for the person a staff call is made for (the
    # tests replace the last two).
    app.state.max_lookup_budget_seconds = resolved.max_lookup_budget_seconds
    app.state.clock = utc_now
    app.state.permission_loader = staff_permissions

    register_error_handlers(app)
    # Every response carries x-request-id; a 403 gets the standard envelope with that reference
    # (the 401 body stays this service's own ApiError body).
    app.add_middleware(CorrelationMiddleware, quiet_paths=("/health", "/healthz", "/ready"))
    register_access_denied_handler(app)
    # The interceptor runs before every route and refuses one that declared nothing. It is added
    # before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(build_interceptor(app, resolved)))

    app.include_router(cases.router)
    app.include_router(onboarding_settings.router)

    @app.get("/ready")
    @public
    async def ready(request: Request) -> JSONResponse:
        """Readiness: the database answers. /health stays a pure liveness check."""
        try:
            async with request.app.state.session_factory() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:  # any failure means "not ready"; the reason is not exposed
            # Exception type only (never the message: it can carry the connection string).
            log.warning("readiness_check_failed", error_type=type(exc).__name__)
            return JSONResponse(
                {"code": "not_ready", "message": "The database is not reachable"}, status_code=503
            )
        return JSONResponse({"status": "ready"})

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": VERSION}

    # Refuse to start with a route the interceptor cannot cover (undeclared, a mounted app...).
    assert_routes_declared(app, docs_ok=resolved.enable_docs)
    assert_audited_routes_declared(app)
    return app
