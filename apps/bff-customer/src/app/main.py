from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from app.auth import is_demo_mode, is_development_env, is_mock_mode
from app.authz import (
    RouteAuthorization,
    assert_routes_declared,
    mark_public,
    permissions_are_enforced,
)
from app.db.engine import dispose_engine, get_sessionmaker
from app.limiter import limiter
from app.logging import configure_logging, get_logger
from app.routes.auth import router as auth_router
from app.routes.brokers import router as brokers_router
from app.routes.current_user import router as current_user_router
from app.routes.customer import router as customer_router
from app.routes.debug import router as debug_router
from app.routes.documents import router as documents_router
from app.routes.guard_demo import router as guard_demo_router  # TEMPORARY: removed with the demo
from app.routes.health import router as health_router
from app.routes.insights import router as insights_router
from app.routes.intake import router as intake_router
from app.routes.legal import router as legal_router
from app.routes.okta_events import router as okta_events_router
from app.routes.onboarding import router as onboarding_router
from app.routes.requirements import router as requirements_router
from app.routes.validation import router as validation_router
from app.signin import install_signin
from app.workflow.demo_seed import seed_if_enabled
from auth_core.session_login import build_auth_router, init_session_login, install_session_login
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from onboard_logging import (
    CorrelationMiddleware,
    init_telemetry,
    register_access_denied_handler,
)
from session_login.select import build_session_backend, login_settings_provider
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

configure_logging()
log = get_logger(__name__)

# The issuer name this BFF puts in the service tokens it mints. Services check it.
SERVICE_TOKEN_ISSUER = "bff-customer"


# auth-core's session routes: each reads the session cookie itself.
_SESSION_LOGIN_PATHS = (
    "/auth/login",
    "/auth/callback",
    "/auth/logout",
    "/auth/session",
    "/auth/session/extend",
    "/auth/me",
)


def _require_safe_prod_config() -> None:
    # Refuse to boot if DEMO_MODE / MOCK_AUTH are on outside an explicit
    # dev environment. Fail-safe rather than allow-listing only
    # "production" — staging / uat / demo / blank / typo'd ENVIRONMENT
    # values would all otherwise silently enable unsigned JWT acceptance.
    # Pulumi.dev.yaml ships the flags as "false"; this guard exists for
    # the copy-paste-into-other-stack regression.
    demo_mode = os.getenv("DEMO_MODE", "false").lower() == "true"
    mock_auth = os.getenv("MOCK_AUTH", "false").lower() == "true"
    if (demo_mode or mock_auth) and not is_development_env():
        raise RuntimeError(
            "DEMO_MODE/MOCK_AUTH must not be enabled outside ENVIRONMENT=local|development|dev. "
            "These flags bypass JWT signature verification and are dev-only."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("startup", version="0.1.0", demo_mode=os.getenv("DEMO_MODE", "false"))
    # ADR-0003 requires loud startup warnings whenever the dev-only flags
    # are on, so a misconfigured deploy (or a developer running with the
    # wrong env loaded) is unmissable rather than buried in an info field.
    if is_demo_mode():
        log.warning("DEBUG CONTROLS ENABLED — this build is NOT production-safe")
    if is_mock_mode():
        log.warning("MOCK AUTH ENABLED — this build does NOT verify tokens against Okta")
    if not permissions_are_enforced():
        # The permission matrix needs a user row, which only database sessions have.
        log.warning(
            "permissions_not_enforced",
            reason="SESSION_BACKEND is not db",
            effect="routes are declared and need a sign-in, but permission codes are not checked",
        )
    seed_if_enabled()
    # Server-side Okta login (cookie session). A no-op when no OKTA_* variables are
    # set, so Bearer-only deployments (mock mode, the Supabase bridge) are unaffected.
    await init_session_login(app)
    yield
    await dispose_engine()
    log.info("shutdown")


def create_app() -> FastAPI:
    _require_safe_prod_config()

    # /docs, /redoc, /openapi.json are attack surface in prod — they
    # enumerate every route and payload shape. Gate them behind
    # ENVIRONMENT so they stay off by default outside dev.
    is_dev = is_development_env()

    app = FastAPI(
        title="API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if is_dev else None,
        redoc_url="/redoc" if is_dev else None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    # Every 403 gets the standard envelope (with the reference to quote) and one access_denied log.
    register_access_denied_handler(app)
    # Deny by default (MPL-351): runs before every route and refuses one that declared nothing.
    # Added before any route, because a router copies the app's dependencies when a route is added.
    app.router.dependencies.append(Depends(RouteAuthorization()))

    cors_origins = [
        o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    ]
    if "*" in cors_origins:
        # Fail fast: "*" with allow_credentials=True is a credential-leak bypass.
        raise RuntimeError("CORS_ORIGINS cannot contain '*' when allow_credentials=True")
    # Middleware wrapping order: Starlette's add_middleware prepends to its
    # user_middleware list, and build_middleware_stack walks it in reverse.
    # Net effect: LAST add_middleware call wraps the OUTSIDE. We want
    # CORS outermost so it handles OPTIONS preflights and so 429 responses
    # from SlowAPI still get CORS headers attached on the way out.
    # Order (innermost → outermost): SlowAPI, Structlog, CORS.
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(CorrelationMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Request-ID", "traceparent"],
        # ADR-0005 AC1: browser code must be able to read the correlation ID.
        expose_headers=["X-Request-ID"],
    )
    # ADR-0005: added last so the OTel span is active when CorrelationMiddleware runs.
    init_telemetry(app, service_name=os.getenv("SERVICE_NAME", "bff-customer"), sqlalchemy=True)

    # SESSION_BACKEND=db keeps sessions in the database through session-core; the default keeps the
    # in-process login. A half-configured db mode stops the boot here.
    install_session_login(
        app,
        default_cookie_name="bff_customer_session",
        required=False,
        backend=build_session_backend(
            login_settings_provider(app),
            issuer_name=SERVICE_TOKEN_ISSUER,
            get_sessionmaker=get_sessionmaker,
        ),
    )

    app.include_router(health_router)
    # Legal pages (terms, privacy): public, before sign-in.
    app.include_router(legal_router)
    app.include_router(auth_router)
    app.include_router(build_auth_router(login_event="customer_login"))
    # The app's own sign-in screens (email -> password -> email code).
    install_signin(app)
    app.include_router(customer_router)
    app.include_router(current_user_router)
    app.include_router(okta_events_router)
    app.include_router(validation_router)
    app.include_router(requirements_router)
    app.include_router(insights_router)
    app.include_router(intake_router)
    app.include_router(documents_router)
    app.include_router(brokers_router)
    app.include_router(onboarding_router)
    if (
        os.getenv("ENABLE_GUARD_DEMO", "false").lower() == "true"
    ):  # TEMPORARY: removed with the demo
        app.include_router(guard_demo_router)
    # ADR-0003: /debug/* is registered conditionally so the routes do not
    # exist in the ASGI app at all when DEMO_MODE is off. Eliminates the
    # surface by construction, on top of the per-handler 404 gate and
    # the boot-time prod-config refusal in _require_safe_prod_config.
    if is_demo_mode():
        app.include_router(debug_router)

    # Routes that come from auth-core and the sign-in package cannot carry our decorator. They run
    # before there is a session (or manage it themselves), so they are declared public here.
    mark_public(
        app,
        paths=_SESSION_LOGIN_PATHS,
        prefixes=("/auth/signin", "/auth/activation", "/auth/recovery"),
    )
    # The service does not start with a route the guard cannot cover.
    assert_routes_declared(app, docs_ok=is_dev)

    _customize_openapi(app)
    return app


def _customize_openapi(app: FastAPI) -> None:
    """Post-process the auto-generated spec.

    Two augmentations FastAPI doesn't surface from route decorators alone:

    1. **Global 401.** Every secured route can return 401 on a missing/expired
       token; FastAPI emits the `security` entry but no matching response, so
       generated clients miss token-expiry handling. We register the response
       once under `components.responses.Unauthorized` and `$ref` it from each
       operation that carries a security entry.
    2. **POST /documents/upload request example.** `Body(openapi_examples=)`
       only works on JSON bodies; multipart `File()`/`Form()` parameters have
       no example hook, so we inject one here next to the auto-generated
       form schema.
    """

    def _augmented_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        _inject_unauthorized(schema)
        _inject_documents_upload_example(schema)
        app.openapi_schema = schema
        return schema

    app.openapi = _augmented_openapi  # type: ignore[method-assign]


def _inject_unauthorized(schema: dict[str, Any]) -> None:
    components = schema.setdefault("components", {})
    responses = components.setdefault("responses", {})
    responses["Unauthorized"] = {
        "description": "Bearer token missing, expired, or invalid",
        "content": {
            "application/json": {
                "example": {"detail": "Not authenticated"},
            }
        },
    }
    ref = {"$ref": "#/components/responses/Unauthorized"}
    for methods in schema.get("paths", {}).values():
        for op in methods.values():
            if isinstance(op, dict) and op.get("security"):
                op.setdefault("responses", {}).setdefault("401", ref)


def _inject_documents_upload_example(schema: dict[str, Any]) -> None:
    upload = schema.get("paths", {}).get("/documents/upload", {}).get("post")
    if upload is None:
        return
    multipart = upload.get("requestBody", {}).get("content", {}).get("multipart/form-data")
    if multipart is None:
        return
    multipart.setdefault(
        "examples",
        {
            "patel_dea_certificate": {
                "summary": "Upload Patel's DEA certificate against their customer record",
                "value": {
                    "file": "<binary PDF body>",
                    "customer_id": "cust-patel-ophthalmology",
                },
            },
        },
    )


app = create_app()
