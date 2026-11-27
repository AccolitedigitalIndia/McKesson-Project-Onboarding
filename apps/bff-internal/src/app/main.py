from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from app.db.engine import check_db_configuration, dispose_engine
from app.mock_federation import build_mock_federation_router
from app.route_audit import assert_routes_authorized
from app.routes import admin, me
from app.staff_access import access_for, require_role
from auth_core.oidc import is_development_env
from auth_core.session_login import (
    CurrentSession,
    SessionStore,
    Settings,
    build_auth_router,
    init_session_login,
    install_session_login,
    signin_gateway,
)
from auth_core.session_login.settings import absolute_url
from fastapi import Depends, FastAPI
from onboard_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)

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

    # /docs, /redoc and /openapi.json list every route and payload: development only.
    is_dev = is_development_env()
    app = FastAPI(
        title="Internal API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if is_dev else None,
        redoc_url="/redoc" if is_dev else None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    app.add_middleware(CorrelationMiddleware)
    # Every 403 gets the standard envelope (with the reference to quote) and one access_denied log;
    # `detail` stays, the staff screens branch on it.
    register_access_denied_handler(app)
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
    if signin_gateway() == "mock":
        # LOCAL DEV ONLY: mock McKesson federation. Registered first so its
        # /auth/login wins over the Okta redirect.
        customer_signin = absolute_url(
            "CUSTOMER_SIGNIN_URL", os.getenv("CUSTOMER_SIGNIN_URL", "http://localhost:5173/login")
        )
        app.include_router(build_mock_federation_router(customer_signin))
    app.include_router(build_auth_router(login_event="staff_login"))
    app.include_router(me.router)
    app.include_router(admin.router)

    @app.get("/api/access")
    async def access(session: CurrentSession) -> dict[str, object]:
        """Which staff screen applies: Command Center, 1.6 or 1.7."""
        result = access_for(session)
        return {
            "status": result.status.value,
            "roles": list(result.roles),
            "name": session.name,
            "email": session.email,
        }

    @app.get("/api/admin/settings", dependencies=[Depends(require_role("admin"))])
    async def admin_settings() -> dict[str, object]:
        """Placeholder for Admin settings: admin role only (else 1.8)."""
        return {"settings": [], "note": "Admin settings are not built yet."}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    # Deny by default: the service does not start with a route that has no authorization.
    assert_routes_authorized(app, docs_ok=is_dev)
    return app


app = create_app()
