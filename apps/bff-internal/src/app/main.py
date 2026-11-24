from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from app.db.engine import check_db_configuration, dispose_engine
from app.routes import admin, me
from auth_core.session_login import (
    SessionStore,
    Settings,
    build_auth_router,
    init_session_login,
    install_session_login,
)
from fastapi import FastAPI
from onboard_logging import CorrelationMiddleware, configure_logging, get_logger, init_telemetry

configure_logging()
log = get_logger(__name__)


def create_app(
    settings: Settings | None = None,
    store: SessionStore | None = None,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        check_db_configuration()  # a bad DATABASE_URL / DB_* value stops the start-up
        await init_session_login(app)
        try:
            yield
        finally:
            await dispose_engine()

    app = FastAPI(title="Internal API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    # Staff login: the shared server-side Okta flow. required=True means it refuses
    # to boot outside local dev if the Okta settings are missing or wrong.
    install_session_login(
        app,
        default_cookie_name="bff_internal_session",
        required=True,
        settings=settings,
        store=store,
        http_client_factory=http_client_factory,
    )
    app.include_router(build_auth_router(login_event="staff_login"))
    app.include_router(me.router)
    app.include_router(admin.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
