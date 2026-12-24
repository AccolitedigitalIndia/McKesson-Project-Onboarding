from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
from app.authz_wiring import COOKIE_NAME, build_interceptor
from app.cases import load_case_source
from app.db.engine import check_db_configuration, dispose_engine, get_sessionmaker
from app.deps import Staff
from app.mock import users as mock_staff
from app.routes import (
    admin,
    cases,
    me,
    onboarding_settings,
    password_users,
    public_docs,
    queue,
    temporal_ui,
    wf_runner,
    workflow,
)
from auth_core.oidc import is_development_env
from auth_core.session_login import (
    SessionStore,
    Settings,
    build_auth_router,
    init_session_login,
    install_session_login,
)
from authz_core import assert_routes_declared, authenticated, mark_public, public, requires
from fastapi import Depends, FastAPI
from mckesson_db.constants import UserType
from mckesson_logging import (
    CorrelationMiddleware,
    configure_logging,
    get_logger,
    init_telemetry,
    register_access_denied_handler,
)
from session_login.password_login_router import PASSWORD_LOGIN_PATHS, password_login_router
from session_login.select import build_session_backend, login_settings_provider

configure_logging()
log = get_logger(__name__)

# The issuer name this BFF puts in the service tokens it mints. Services check it.
SERVICE_TOKEN_ISSUER = "bff-internal"

# auth-core's session routes: each reads the session cookie
# itself or starts one, so they are declared public for the interceptor.
_SESSION_LOGIN_PATHS = (
    "/auth/login",
    "/auth/callback",
    "/auth/logout",
    "/auth/session",
    "/auth/session/extend",
    "/auth/me",
)

# What the staff app's route guards look for in ``roles`` (STAFF_ROLES in @mckesson/api-types): the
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
        load_case_source()  # so does a bad CASE_SOURCE (mock outside local/dev included)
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
    # memory keeps the in-process login (local only) and is refused outside local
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
    if mock_staff.enabled():
        # LOCAL ONLY (app.mock): the mock staff sign-in. Registered first so its /auth/login wins.
        from app.mock.federation import build_mock_federation_router

        log.warning("mock_signin_enabled", reason="SIGNIN_GATEWAY=mock (local only)")
        app.include_router(build_mock_federation_router())
    # A staff member who holds no role is refused like any other failed sign-in (no session, the
    # failure screen with a support reference): no special "role pending" page.
    app.include_router(build_auth_router(login_event="staff_login"))
    # Dev and QA only (PASSWORD_LOGIN, ADR-0009): POST /auth/password/login for staff. The route
    # does not exist anywhere else, and the flag in another environment stops the boot here.
    password_login = password_login_router(only_user_type=UserType.INTERNAL.value)
    if password_login is not None:
        app.include_router(password_login)
        # The same switch brings the admin's CSV import of those people (roles.manage only).
        app.include_router(password_users.router)
    app.include_router(me.router)
    app.include_router(admin.router)
    app.include_router(queue.router)
    app.include_router(cases.router)
    app.include_router(workflow.router)
    app.include_router(onboarding_settings.router)
    if wf_runner.enabled():  # a dev and demo tool: off unless WF_RUNNER_UI=true
        app.include_router(wf_runner.router)
    if temporal_ui.enabled():  # the Temporal web UI, read only: off unless TEMPORAL_UI_PROXY=true
        app.include_router(temporal_ui.router)
    if (
        public_docs.enabled()
    ):  # docs/public at /public-docs, no sign-in: off unless PUBLIC_DOCS=true
        public_docs.docs_root()  # a missing folder stops the boot here, not a later request
        app.include_router(public_docs.router)

    @app.get("/api/access")
    @authenticated
    async def access(staff: Staff) -> dict[str, object]:
        """Which staff screen applies: Command Center or 1.7 (the role no longer gives access).
        Read from the portal's own tables on every call; the interceptor already refused anyone
        who is not an active, pre-provisioned staff member."""
        granted = bool(staff.permissions)
        # No permission, no roles: someone already signed in whose role was taken away. A sign-in
        # with no role gets no session at all; the staff app shows 1.7 for this one.
        roles = [*staff.groups, *([ADMIN_ROLE_LABEL] if staff.has(admin.ADMIN_PERMISSION) else [])]
        return {
            "status": "granted" if granted else "role_pending",
            "roles": roles if granted else [],
            "groups": list(staff.groups),
            "permissions": list(staff.permissions),
            "name": staff.name,
            "email": staff.email,
            "tenants": [{"code": t.code, "name": t.name} for t in staff.tenants],
            "is_super": staff.is_super,
            # The role whose dashboard the person works in: the one they chose and still hold,
            # else their highest-priority role. None for someone with no dashboard role.
            "current_role": next((r.value for r in queue.queue_roles(staff)), None),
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

    # Routes that come from auth-core cannot carry our decorator.
    mark_public(app, paths=(*_SESSION_LOGIN_PATHS, *PASSWORD_LOGIN_PATHS))
    # The service does not start with a route the interceptor cannot cover.
    assert_routes_declared(app, docs_ok=is_dev)
    return app


app = create_app()
