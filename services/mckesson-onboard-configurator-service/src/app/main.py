"""Entry point of the configurator service.

Owns the ``config`` schema: the Configurator (draft, edit, validate, approve, publish a workflow
version; ``/configurator/...``, for the staff BFF) and the read API the workflow runner uses at run
time (``routes/catalog.py``). It reads no other schema: who may configure is asked of the
user-service.

Run with ``uvicorn app.main:create_app --factory`` (it reads DATABASE_URL,
CONFIGURATOR_SERVICE_TOKENS, USER_SERVICE_URL and USER_SERVICE_TOKEN from the environment).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from audit_core import assert_audited_routes_declared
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
from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.deps import staff_permissions
from app.errors import register_error_handlers
from app.guard import build_interceptor
from app.identity import UserDirectory, UserServiceClient
from app.identity import use as use_identity
from app.routes import case_views, catalog, configurator, health, portal_settings

os.environ.setdefault("SERVICE_NAME", "configurator-service")
os.environ.setdefault("APP_VERSION", __version__)
configure_logging()
log = get_logger(__name__)


def create_app(settings: Settings | None = None, identity: UserDirectory | None = None) -> FastAPI:
    """The app. ``identity`` replaces the user-service client (a test brings its own)."""
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(resolved)
        app.state.session_factory = build_session_factory(engine)
        users: UserServiceClient | None = None
        if identity is not None:
            use_identity(identity)
        elif resolved.user_service_url:
            users = UserServiceClient.from_config(
                base_url=resolved.user_service_url,
                service_token=resolved.user_service_token,
                timeout_seconds=resolved.user_service_timeout_seconds,
            )
            use_identity(users)
        log.info("configurator_service_started")
        try:
            yield
        finally:
            if users is not None:
                use_identity(None)
                await users.aclose()
            await engine.dispose()
            log.info("configurator_service_stopped")

    # The built-in docs routes are open to anyone, so they are off unless asked for.
    docs = resolved.enable_docs
    app = FastAPI(
        title="Configurator service",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.service_tokens = dict(resolved.service_tokens)
    app.state.allow_dev_actor = resolved.allow_dev_actor
    app.state.permission_loader = staff_permissions  # tests replace it
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    register_error_handlers(app)
    register_access_denied_handler(app)  # a 403 carries the standard envelope and its reference
    # The interceptor runs before every route and refuses one that declared nothing. It is added
    # before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(build_interceptor()))
    app.include_router(configurator.router)
    app.include_router(portal_settings.router)
    app.include_router(case_views.router)
    app.include_router(catalog.router)
    app.include_router(health.router)
    # Refuse to start with a route the interceptor cannot cover (undeclared, a mounted app...).
    assert_routes_declared(app, docs_ok=docs)
    assert_audited_routes_declared(app)
    return app
