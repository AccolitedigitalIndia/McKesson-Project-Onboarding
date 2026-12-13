# Rule service (onboard-rules): CRUD, drafts, versions, status workflow, validation, audit.
# Internal-only backend: called by the MCP server / BFF over HTTP, never by a browser. Every route
# is guarded (service key + the acting person's permissions from the database): see guard.py.
#
# Run with `uvicorn onboard_rules.main:app` (the app is built on first use, so importing this
# module reads no settings) or `--factory onboard_rules.main:create_app`.
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from authz_core import assert_routes_declared
from fastapi import Depends, FastAPI
from mckesson_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)
from sqlalchemy.orm import Session

from . import __version__
from .config import Settings, get_settings
from .db import get_engine, init_db
from .deps import load_actor_access
from .errors import register_error_handlers
from .guard import build_interceptor
from .routers import catalog, health, rules, validation
from .seed import seed_if_empty
from .service import get_catalog

configure_logging()
log = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        init_db()
        if resolved.seed_on_start:
            with Session(get_engine()) as session:
                seeded = seed_if_empty(session, get_catalog())
            log.info("rules_seeded", count=seeded)
        log.info("rule_service_started", version=__version__, environment=resolved.environment)
        yield
        log.info("rule_service_stopped")

    # The built-in docs routes are open to anyone, so they are off unless asked for (local only).
    docs = resolved.enable_docs
    app = FastAPI(
        title="Onboard Rules Service",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.service_tokens = dict(resolved.service_tokens)
    app.state.permission_loader = load_actor_access  # tests replace it
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    register_error_handlers(app)
    register_access_denied_handler(app)  # a 403 carries the standard envelope and its reference
    # The interceptor runs before every route and refuses one that declared nothing. It is added
    # before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(build_interceptor()))
    # validation first: /rules/validate must not be read as /rules/{rule_id}
    app.include_router(validation.router)
    app.include_router(rules.router)
    app.include_router(catalog.router)
    app.include_router(health.router)
    # Refuse to start with a route the interceptor cannot cover (undeclared, a mounted app...).
    assert_routes_declared(app, docs_ok=docs)
    return app


def __getattr__(name: str) -> Any:
    """``app`` for ``uvicorn onboard_rules.main:app``: built on first access, then kept."""
    if name == "app":
        built = create_app()
        globals()["app"] = built
        return built
    raise AttributeError(name)
