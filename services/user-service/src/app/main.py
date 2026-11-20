from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.errors import register_error_handlers
from app.routes import users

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

    register_error_handlers(app)
    app.include_router(users.router)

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
