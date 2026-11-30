from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from app.authz_wiring import COOKIE_NAME, build_interceptor
from app.db.engine import check_db_configuration, dispose_engine, get_sessionmaker
from app.deps import Staff
from app.mock_federation import build_mock_federation_router
from app.routes import admin, me
from auth_core.oidc import is_development_env
from auth_core.session_login import (
    SessionStore,
    Settings,
    build_auth_router,
    init_session_login,
    install_session_login,
    signin_gateway,
)
from auth_core.session_login.settings import absolute_url
from authz_core import assert_routes_declared, authenticated, mark_public, public, requires
from fastapi import Depends, FastAPI
from mckesson_db.constants import UserType
from onboard_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)
from session_login.select import build_session_backend, login_settings_provider

configure_logging()
log = get_logger(__name__)

# The issuer name this BFF puts in the service tokens it mints. Services check it.
SERVICE_TOKEN_ISSUER = "bff-internal"

# auth-core's session routes (and the mock federation's /auth/login): each reads the session cookie
# itself or starts one, so they are declared public for the interceptor.
_SESSION_LOGIN_PATHS = (
    "/auth/login",
    "/auth/callback",
    "/auth/logout",
    "/auth/session",
    "/auth/session/extend",
    "/auth/me",
)

# What the staff app's route guards look for in ``roles`` (STAFF_ROLES in @lasso/api-types): the
# admin screen is for whoever may manage roles. Display only: the server checks the permission.
ADMIN_ROLE_LABEL = "admin"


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
    # Deny by default (MPL-351): the shared interceptor runs before every route, refuses one that
    # declared nothing and reads the caller's permissions from the database on every call.
    # Added before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(build_interceptor()))
    app.add_middleware(CorrelationMiddleware)
    # Every 403 gets the standard envelope (with the reference to quote) and one access_denied log;
    # `detail` stays, the staff screens branch on it.
    register_access_denied_handler(app)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
    # Staff login: the shared server-side Okta flow. required=True means it refuses to boot
    # outside local dev if the Okta settings are missing or wrong. SESSION_BACKEND=db (the default)
    # keeps sessions in the database through session-core and lets only internal users sign in;
    # memory keeps the in-process login (the local mock federation) and is refused outside local
    # development. A half-configured db mode stops the boot here.
    install_session_login(
        app,
        default_cookie_name=COOKIE_NAME,
        required=True,
        settings=settings,
        store=store,
        http_client_factory=http_client_factory,
        backend=build_session_backend(
            login_settings_provider(app),
            http_client_factory,
            issuer_name=SERVICE_TOKEN_ISSUER,
            get_sessionmaker=get_sessionmaker,
            only_user_type=UserType.INTERNAL.value,
        ),
    )
    if signin_gateway() == "mock":
        # LOCAL DEV ONLY: mock McKesson federation. Registered first so its
        # /auth/login wins over the Okta redirect.
        customer_signin = absolute_url(
            "CUSTOMER_SIGNIN_URL", os.getenv("CUSTOMER_SIGNIN_URL", "http://localhost:5173/login")
        )
        app.include_router(build_mock_federation_router(customer_signin))
    # A sign-in refused for want of a role lands on the staff app's "role being set up" page.
    app.include_router(build_auth_router(login_event="staff_login", role_pending_redirect=True))
    app.include_router(me.router)
    app.include_router(admin.router)

    @app.get("/api/access")
    @authenticated
    async def access(staff: Staff) -> dict[str, object]:
        """Which staff screen applies: Command Center or 1.7 (role being set up). Read from the
        portal's own tables on every call; the interceptor already refused anyone who is not an
        active, pre-provisioned staff member."""
        granted = bool(staff.permissions)
        # No permission, no roles: the staff app shows the "role being set up" screen.
        roles = [*staff.groups, *([ADMIN_ROLE_LABEL] if staff.has(admin.ADMIN_PERMISSION) else [])]
        return {
            "status": "granted" if granted else "role_pending",
            "roles": roles if granted else [],
            "groups": list(staff.groups),
            "permissions": list(staff.permissions),
            "name": staff.name,
            "email": staff.email,
        }

    @app.get("/api/admin/settings")
    @requires(admin.ADMIN_PERMISSION)
    async def admin_settings() -> dict[str, object]:
        """Placeholder for Admin settings: staff who may manage roles only (else 1.8)."""
        return {"settings": [], "note": "Admin settings are not built yet."}

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    # Routes that come from auth-core and the mock federation cannot carry our decorator.
    mark_public(app, paths=_SESSION_LOGIN_PATHS)
    # The service does not start with a route the interceptor cannot cover.
    assert_routes_declared(app, docs_ok=is_dev)
    return app


app = create_app()
