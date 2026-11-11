"""Application factory.

Internal-only service: nothing here is called by a browser; a BFF
(`apps/bff-customer`, `apps/bff-internal`) reaches it over the private network.

Startup order (lifespan):
  1. load Settings  — fails fast if DATABASE_URL is missing/invalid
  2. configure logging
  3. create the engine + sessionmaker and put them on `app.state`
Connections are opened lazily, so the process starts even if Postgres is
down; `/health` then reports 503 until the database is reachable.

Migrations are NOT run here. Run `alembic upgrade head` as a separate
release step (compose `migrate` service / pipeline step) so several replicas
starting at once never race on the schema.
"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app import __version__
from app.clients.catalog import CatalogClient
from app.clients.rules import RulesClient
from app.config import Settings, get_settings
from app.db.engine import create_engine, create_probe_engine, create_sessionmaker
from app.engine import StepEvaluator
from app.errors import DecisionError
from app.logging import configure_logging, get_logger
from app.routes.decisions import router as decisions_router
from app.routes.health import router as health_router
from app.service import DecisionService

log = get_logger(__name__)

_UNLOGGED_PATHS = frozenset({"/health", "/livez"})
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,128}")


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or get_settings()
        configure_logging(
            service_name=resolved.service_name, level=resolved.log_level, fmt=resolved.log_format
        )
        engine = create_engine(resolved)
        probe_engine = create_probe_engine(resolved)
        app.state.settings = resolved
        app.state.engine = engine
        app.state.probe_engine = probe_engine
        app.state.sessionmaker = create_sessionmaker(engine)
        # Read-only upstream clients share one HTTP client with a hard timeout.
        http = httpx.AsyncClient(timeout=resolved.upstream_timeout_seconds)
        app.state.decision_service = DecisionService(
            RulesClient(resolved, http), CatalogClient(resolved, http), StepEvaluator()
        )
        log.info("startup", version=__version__, environment=resolved.environment)
        try:
            yield
        finally:
            await http.aclose()
            await engine.dispose()
            await probe_engine.dispose()
            log.info("shutdown")

    app = FastAPI(title="Onboard Decision Service", version=__version__, lifespan=lifespan)

    @app.exception_handler(DecisionError)
    async def decision_error(_: Request, exc: DecisionError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status_code)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Honour a well-formed upstream request id (from the BFF) so one id
        # follows the request across services; mint one otherwise. The value
        # goes into every log line, so don't trust arbitrary length/content.
        inbound = request.headers.get("x-request-id", "")
        request_id = inbound if _REQUEST_ID_RE.fullmatch(inbound) else str(uuid.uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id, method=request.method, path=request.url.path
        )
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Unhandled error: log it structured, with the request id, and
            # answer a plain 500 that still carries the id for correlation.
            log.exception(
                "request_failed", duration_ms=round((time.perf_counter() - start) * 1000, 1)
            )
            return JSONResponse(
                {"detail": "Internal Server Error"},
                status_code=500,
                headers={"x-request-id": request_id},
            )
        response.headers["x-request-id"] = request_id
        if request.url.path not in _UNLOGGED_PATHS:
            log.info(
                "request_completed",
                status_code=response.status_code,
                duration_ms=round((time.perf_counter() - start) * 1000, 1),
            )
        return response

    app.include_router(health_router)
    app.include_router(decisions_router)
    return app


app = create_app()
