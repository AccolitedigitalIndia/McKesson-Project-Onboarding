from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from app.config import ConfigError, Settings, load_settings
from app.logging import configure_logging, get_logger
from app.routes import auth as auth_routes
from app.sessions import InMemorySessionStore, SessionStore
from auth_core.oidc import is_development_env
from fastapi import FastAPI

configure_logging()
logger = get_logger(__name__)


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10.0)


def create_app(
    settings: Settings | None = None,
    store: SessionStore | None = None,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.settings is None:
            try:
                app.state.settings = load_settings()
            except ConfigError as e:
                # Outside local dev a half-configured login must stop the boot,
                # not silently serve a broken auth surface.
                if not is_development_env():
                    raise
                logger.warning("auth_not_configured", error=str(e))
        yield

    app = FastAPI(title="Internal API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store or InMemorySessionStore()
    app.state.http_client_factory = http_client_factory or _default_client_factory
    app.include_router(auth_routes.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
