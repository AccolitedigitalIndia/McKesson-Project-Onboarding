from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.deps import require_service_token
from app.errors import register_error_handlers
from app.routes import access, users
from app.routes._guard_demo import build_demo_router  # TEMPORARY: removed in the follow-up PR

VERSION = "0.1.0"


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

    app = FastAPI(title="User Service", version=VERSION, lifespan=lifespan)
    app.state.service_token = resolved.service_token

    register_error_handlers(app)
    guard = [Depends(require_service_token)]
    app.include_router(users.router, dependencies=guard)
    for router in access.routers:
        app.include_router(router, dependencies=guard)
    if resolved.enable_guard_demo:  # TEMPORARY: removed in the follow-up PR
        # Its own guard (a per-call service token), not the shared secret above.
        app.include_router(build_demo_router(app, resolved))

    @app.get("/ready")
    async def ready(request: Request) -> JSONResponse:
        """Readiness: the database answers. /health stays a pure liveness check."""
        try:
            async with request.app.state.session_factory() as session:
                await session.execute(text("SELECT 1"))
        except Exception:  # any failure means "not ready"; the reason is not exposed
            return JSONResponse(
                {"code": "not_ready", "message": "The database is not reachable"}, status_code=503
            )
        return JSONResponse({"status": "ready"})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": VERSION}

    return app
