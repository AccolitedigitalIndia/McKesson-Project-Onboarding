"""The customer BFF's wiring of the shared interceptor (authz-core, MPL-351), without a database.

The interceptor's own rules (declarations, decision order, fail closed) are tested in
packages/python/mckesson-onboard-authz-core. Here: the real app is wired with it, every route
declares something, the declarations match the permission matrix, and what this BFF adds around the
resolver (one authentication per request, the CSRF check and the log context on the cookie path, the
``onboard.user`` row of a mock / Bearer caller, the 403 envelope) holds. The database reads are
stood in for by tests/conftest.py (``_mock_users_without_a_database``) unless a test says otherwise;
the same rules against PostgreSQL are in itests/test_role_matrix_routes.py.
"""

from __future__ import annotations

import importlib
import time
import uuid
from collections.abc import Iterator

import jwt
import pytest
from app import authz_wiring
from app.auth import AUTH_CONTEXT_STATE, CurrentUser
from app.authz_wiring import AppPermissionSource, CustomerCallerResolver
from app.main import create_app
from auth_core.oidc import AuthContext
from auth_core.session_login import TokenSet
from auth_core.session_login.settings import Settings
from authz_core import (
    AuthzConfigError,
    Caller,
    Interceptor,
    assert_routes_declared,
    declaration_of,
    get_caller,
    requires,
)
from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from mckesson_db.permission_matrix import ACTIONS, ROLES
from mckesson_logging import get_logger
from structlog.testing import capture_logs

COOKIE = "bff_customer_session"
ISSUER = "https://idp.test/oauth2/default"
ORIGIN = "http://localhost"

# ── helpers ──────────────────────────────────────────────────────────────────────────────────


def bearer(
    secret: str, *, email: str = "alice@example.test", groups: list[str] | None = None
) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": f"user-{email.split('@')[0]}",
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": groups if groups is not None else ["onboarding:user"],
        "email": email,
        "org_id": "org-1",
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


_LOGGING_MODULES = (
    "authz_core.interceptor",
    "session_login.resolvers",
    "session_login.identity_rows",
    "session_login.backend",
    "session_login.user_lookup",
    "session_core.resolvers",
)


@pytest.fixture(autouse=True)
def _fresh_session_login_loggers(monkeypatch: pytest.MonkeyPatch) -> None:
    """``capture_logs`` only sees loggers not yet used: structlog caches the processor chain of a
    logger on its first use (``cache_logger_on_first_use``), and in a full run the integration
    tests have already used these. A fresh logger per test keeps the capture order-proof."""
    for name in _LOGGING_MODULES:
        module = importlib.import_module(name)
        monkeypatch.setattr(module, "log", get_logger(name))


def _api_routes(app: FastAPI) -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute)]


def _interceptor(app: FastAPI) -> Interceptor:
    return next(
        d.dependency for d in app.router.dependencies if isinstance(d.dependency, Interceptor)
    )


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oa",
        client_secret="s",
        redirect_uri=f"{ORIGIN}/auth/callback",
        web_origin=ORIGIN,
        authorize_url=f"{ISSUER}/v1/authorize",
        token_url=f"{ISSUER}/v1/token",
        revoke_url=f"{ISSUER}/v1/revoke",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name=COOKIE,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )


class CountingBackend:
    """A session backend that knows one cookie, ``good``, and counts every authentication."""

    def __init__(self, context: AuthContext) -> None:
        self.context = context
        self.calls = 0

    def cookie_max_age(self) -> int:
        return 60

    async def login(
        self, claims: dict[str, object], tokens: TokenSet, *, dpop_key: object = None
    ) -> str:
        return "good"

    async def authenticate(self, cookie: str) -> AuthContext:
        self.calls += 1
        if cookie != "good":
            raise HTTPException(status_code=401, detail="Not authenticated")
        return self.context

    async def logout(self, cookie: str) -> None:
        return None


DB_USER = uuid.UUID("00000000-0000-0000-0000-00000000c001")


def _db_customer() -> AuthContext:
    """What SessionCoreBackend returns for a customer: the user row's id, no groups."""
    return AuthContext(
        user_id="00u-patel",
        idp_user_id="00u-patel",
        org_id="",
        email="private.patel@example.test",
        groups=[],
        is_internal=False,
        user_uid=DB_USER,
    )


@pytest.fixture
def real_app() -> FastAPI:
    return create_app()


def _with_cookie_login(app: FastAPI, backend: CountingBackend) -> TestClient:
    state = app.state.session_login
    state.settings = _settings()
    state.backend = backend
    client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    client.cookies.set(COOKIE, "good")
    return client


# ── every route declares something; the declarations match the matrix ────────────────────────


def test_every_route_in_the_app_has_a_declaration(real_app: FastAPI) -> None:
    routes = _api_routes(real_app)
    assert len(routes) >= 40  # the real routes, not an empty list
    undeclared = [r.path for r in routes if declaration_of(r.endpoint) is None]
    assert undeclared == []
    assert_routes_declared(real_app, docs_ok=True)  # and the start-up audit agrees


def test_the_real_app_runs_the_shared_interceptor(real_app: FastAPI) -> None:
    assert isinstance(_interceptor(real_app), Interceptor)
    assert not hasattr(authz_wiring, "permissions_are_enforced")


def test_an_undeclared_route_stops_the_start(real_app: FastAPI) -> None:
    @real_app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {}

    with pytest.raises(AuthzConfigError, match="/forgotten"):
        assert_routes_declared(real_app, docs_ok=True)


def test_a_forgotten_decorator_is_a_403_with_one_route_undeclared_line(
    real_app: FastAPI, mock_jwt_secret: str
) -> None:
    @real_app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"ok": "should never be reached"}

    client = TestClient(real_app, raise_server_exceptions=False)
    with capture_logs() as logs:
        signed_in = client.get("/forgotten", headers=bearer(mock_jwt_secret))
        anonymous = client.get("/forgotten")
    assert signed_in.status_code == anonymous.status_code == 403
    assert [e["reason"] for e in logs if e["event"] == "access_denied"] == [
        "route_undeclared",
        "route_undeclared",
    ]


def test_mark_public_declares_the_sign_in_routes_and_nothing_else(real_app: FastAPI) -> None:
    public = {r.path for r in _api_routes(real_app) if _kind(r) == "public"}
    for path in ("/auth/login", "/auth/callback", "/auth/logout", "/auth/session", "/auth/me"):
        assert path in public, path
    assert any(p.startswith("/auth/signin") for p in public)


PROTECTED_PREFIXES = (
    "/customer",
    "/onboarding",
    "/documents",
    "/brokers",
    "/insights",
    "/validation",
    "/requirements",
    "/intake",
    "/me",
)


def _kind(route: APIRoute) -> str | None:
    declaration = declaration_of(route.endpoint)
    return declaration.kind if declaration else None


def test_no_data_route_is_public(real_app: FastAPI) -> None:
    for route in _api_routes(real_app):
        if route.path.startswith(PROTECTED_PREFIXES):
            assert _kind(route) != "public", route.path


def test_no_route_of_this_bff_is_for_trusted_services(real_app: FastAPI) -> None:
    # A BFF holds no service credential: such a route could never be called.
    assert all(_kind(r) != "trusted_service" for r in _api_routes(real_app))


def test_every_permission_code_a_route_names_is_in_the_matrix(real_app: FastAPI) -> None:
    for route in _api_routes(real_app):
        declaration = declaration_of(route.endpoint)
        for code in declaration.codes if declaration else ():
            assert code in ACTIONS, f"{route.path} names unknown permission {code}"


# What each role may reach, worked out from the matrix by hand (not from the decorators).
_STAFF = {r for r in ROLES if r not in ("primary", "secondary")}
_CUSTOMER = {"primary", "secondary"}
NEW_ROLES = {"bd.sales_ae", "customer_success.specialist", "technology.specialist"}
_EVERYONE = set(ROLES)
EXPECTED: dict[tuple[str, str], set[str]] = {
    ("GET", "/customers"): {
        "onboarding.team_lead",
        "portal.admin",
        *NEW_ROLES,  # they hold the former credit.team_lead set (ROLE_0002)
    },
    ("GET", "/customer/cust-1"): _EVERYONE,
    ("GET", "/insights/cust-1"): _EVERYONE,
    ("GET", "/validation/cust-1"): _EVERYONE,
    ("GET", "/requirements/config"): _EVERYONE,
    ("GET", "/settings/intake"): _EVERYONE,
    ("GET", "/settings/document-upload"): _EVERYONE,
    ("GET", "/onboarding/sub-1/status"): _EVERYONE,
    ("POST", "/onboarding/sub-1/action"): _STAFF,
    ("POST", "/onboarding/save"): _CUSTOMER,
    ("POST", "/onboarding/submit"): _CUSTOMER,
    ("POST", "/documents/upload"): _CUSTOMER,
    ("GET", "/documents/upl-1"): _CUSTOMER,
    ("POST", "/intake/classify"): _CUSTOMER,
    ("GET", "/brokers/dea/DE1"): _CUSTOMER,
    ("GET", "/brokers/accreditation/123"): _CUSTOMER,
    ("GET", "/brokers/credit/12-3456789"): _CUSTOMER,
}


@pytest.mark.parametrize("role", sorted(ROLES))
@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED))
def test_each_role_of_the_matrix_reaches_exactly_the_routes_it_should(
    real_app: FastAPI,
    mock_jwt_secret: str,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    method: str,
    path: str,
) -> None:
    async def role_codes(self: object, caller: Caller) -> frozenset[str]:
        return ROLES[role]

    monkeypatch.setattr(AppPermissionSource, "codes_for", role_codes)
    client = TestClient(real_app, raise_server_exceptions=False)
    response = client.request(method, path, headers=bearer(mock_jwt_secret))
    if role in EXPECTED[(method, path)]:
        assert response.status_code not in (401, 403), f"{role} should reach {method} {path}"
    else:
        assert response.status_code == 403, f"{role} must be refused {method} {path}"


def test_a_user_with_no_role_reaches_only_me(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing(self: object, caller: Caller) -> frozenset[str]:
        return frozenset()

    monkeypatch.setattr(AppPermissionSource, "codes_for", nothing)
    client = TestClient(real_app, raise_server_exceptions=False)
    headers = bearer(mock_jwt_secret)
    for method, path in sorted(EXPECTED):
        assert client.request(method, path, headers=headers).status_code == 403, path
    assert client.get("/me", headers=headers).status_code not in (401, 403)


def test_every_declared_data_route_is_in_the_matrix_table(real_app: FastAPI) -> None:
    """A new data route must be added to EXPECTED, so its role access is decided on purpose."""
    covered = {
        (m, r.path)
        for r in _api_routes(real_app)
        for m in r.methods
        if _kind(r) not in ("public", "authenticated")
    }
    templated = {
        (
            m,
            p.replace("cust-1", "{customer_id}")
            .replace("sub-1", "{submission_id}")
            .replace("upl-1", "{upload_id}")
            .replace("DE1", "{license_number}")
            .replace("/123", "/{npi}")
            .replace("12-3456789", "{tax_id}"),
        )
        for m, p in EXPECTED
    }
    assert covered == templated, covered ^ templated


# ── a mock / Bearer caller is matched to its user row (no row: 403, never an allow) ──────────


def test_a_bearer_caller_without_a_user_row_is_403_and_logged_once(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_row(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        return []

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", no_row)
    client = TestClient(real_app, raise_server_exceptions=False)
    headers = bearer(mock_jwt_secret, email="private.person@example.test")
    with capture_logs() as logs:
        responses = [
            client.get("/requirements/config", headers=headers),  # @requires_any
            client.get("/me", headers=headers),  # @authenticated: a row is still needed
        ]
    assert [r.status_code for r in responses] == [403, 403]
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert [e["reason"] for e in denied] == ["no_user_row", "no_user_row"]
    # The email is the lookup key, never logged. (A mock token's `sub` is made from its local part.)
    assert "private.person@example.test" not in repr(logs)
    assert headers["Authorization"].split()[1] not in repr(logs)


def test_two_rows_with_one_email_are_refused_not_guessed(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def two_rows(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        return [uuid.uuid4(), uuid.uuid4()]

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", two_rows)
    client = TestClient(real_app, raise_server_exceptions=False)
    with capture_logs() as logs:
        response = client.get("/requirements/config", headers=bearer(mock_jwt_secret))
    assert response.status_code == 403
    assert [e["reason"] for e in logs if e["event"] == "access_denied"] == ["user_ambiguous"]


def test_the_row_is_looked_up_by_email_and_by_the_callers_type(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, str]] = []
    found = uuid.uuid4()
    seen: list[Caller] = []

    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        asked.append((email, user_type))
        return [found]

    async def codes(self: object, caller: Caller) -> frozenset[str]:
        seen.append(caller)
        return frozenset(ACTIONS)

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", lookup)
    monkeypatch.setattr(AppPermissionSource, "codes_for", codes)
    client = TestClient(real_app, raise_server_exceptions=False)
    client.get("/requirements/config", headers=bearer(mock_jwt_secret, email="c@clinic.test"))
    staff = bearer(mock_jwt_secret, email="s@mck.test", groups=["onboarding:admin"])
    client.get("/requirements/config", headers=staff)
    assert asked == [("c@clinic.test", "external"), ("s@mck.test", "internal")]
    assert [c.user_uid for c in seen] == [found, found]


def test_a_user_lookup_failure_is_503_never_an_allow(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        raise RuntimeError("password=hunter2 is in this message")

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", broken)
    client = TestClient(real_app, raise_server_exceptions=False)
    with capture_logs() as logs:
        response = client.get("/me", headers=bearer(mock_jwt_secret))
    assert response.status_code == 503
    assert [e["error"] for e in logs if e["event"] == "user_lookup_failed"] == ["RuntimeError"]
    assert "hunter2" not in repr(logs)


def test_without_a_database_the_permission_check_fails_closed(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No stand-in: the real reads, with DATABASE_URL unset, are a 503 (never a skipped check)."""
    from app.db.engine import get_sessionmaker

    async def real_lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        async with get_sessionmaker()() as db:  # raises: DATABASE_URL is not set
            raise AssertionError(f"unreachable {db}")

    async def real_codes(self: object, caller: Caller) -> frozenset[str] | None:
        from authz_core import DbPermissionSource

        return await DbPermissionSource(get_sessionmaker()).codes_for(caller)

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", real_lookup)
    client = TestClient(real_app, raise_server_exceptions=False)
    assert client.get("/requirements/config", headers=bearer(mock_jwt_secret)).status_code == 503

    async def a_row(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        return [uuid.uuid4()]

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", a_row)
    monkeypatch.setattr(AppPermissionSource, "codes_for", real_codes)
    assert client.get("/requirements/config", headers=bearer(mock_jwt_secret)).status_code == 503


# ── carry-over invariants of the cookie path ─────────────────────────────────────────────────


def test_one_authenticate_per_request(real_app: FastAPI) -> None:
    """The resolver authenticates the cookie once; the handler's CurrentUser reuses that answer."""
    backend = CountingBackend(_db_customer())
    client = _with_cookie_login(real_app, backend)
    me = client.get("/me")  # @authenticated, the handler takes CurrentUser
    # Past the interceptor: the handler answers (no customer directory in this test).
    assert me.json() == {"detail": "Customer directory is not configured"}
    assert backend.calls == 1
    # @requires_any, the handler takes CurrentUser
    assert client.get("/requirements/config?archetype=gpo").status_code == 200
    assert backend.calls == 2


def test_the_handler_gets_the_context_the_resolver_authenticated() -> None:
    backend = CountingBackend(_db_customer())
    app = create_app()

    @app.get("/probe")
    @requires("access.send_invitation")
    async def probe(request: Request, user: CurrentUser) -> dict[str, object]:
        caller = get_caller(request)
        return {
            "same": user is getattr(request.state, AUTH_CONTEXT_STATE),
            "user_uid": str(caller.user_uid),
            "tenants": sorted(str(t) for t in caller.tenant_uids),
        }

    body = _with_cookie_login(app, backend).get("/probe").json()
    assert body == {"same": True, "user_uid": str(DB_USER), "tenants": []}
    assert backend.calls == 1


def test_a_cookie_callers_caller_never_carries_tenants(real_app: FastAPI) -> None:
    """The cookie path names no tenant (``tenant_uids`` is empty): which customer a caller may see
    is decided by app.access from the user's link, never from the Caller. A handler that read
    ``tenant_uids`` would see no customer at all."""
    seen: list[Caller] = []

    async def codes(self: object, caller: Caller) -> frozenset[str]:
        seen.append(caller)
        return frozenset(ACTIONS)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(AppPermissionSource, "codes_for", codes)
        _with_cookie_login(real_app, CountingBackend(_db_customer())).get("/requirements/config")
    assert seen and all(c.tenant_uids == frozenset() for c in seen)
    assert seen[0].user_uid == DB_USER and seen[0].user_type == "external"


def test_a_cookie_call_without_the_right_origin_is_refused(real_app: FastAPI) -> None:
    """The same-origin (CSRF) check still runs for every state-changing cookie call."""
    backend = CountingBackend(_db_customer())
    client = _with_cookie_login(real_app, backend)
    with capture_logs() as logs:
        cross_site = client.post("/onboarding/save", json={}, headers={"Origin": "https://evil"})
        no_origin = client.post("/onboarding/save", json={})
    assert cross_site.status_code == no_origin.status_code == 403
    assert cross_site.json()["detail"] == "Origin not allowed"
    assert len([e for e in logs if e["event"] == "access_denied"]) == 2  # one line each
    # With the app's own origin it gets past the check (and fails on the empty body instead).
    same_site = client.post("/onboarding/save", json={}, headers={"Origin": ORIGIN})
    assert same_site.status_code == 422


def test_a_bearer_call_needs_no_origin(real_app: FastAPI, mock_jwt_secret: str) -> None:
    client = TestClient(real_app, raise_server_exceptions=False)
    response = client.post("/onboarding/save", json={}, headers=bearer(mock_jwt_secret))
    assert response.status_code == 422  # past the interceptor; refused only for the empty body


def test_the_cookie_path_binds_the_caller_to_the_log_context(real_app: FastAPI) -> None:
    client = _with_cookie_login(real_app, CountingBackend(_db_customer()))
    with capture_logs() as logs:
        client.post("/onboarding/save", json={}, headers={"Origin": "https://evil"})
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert denied and denied[0].get("idp_user_id") == "00u-patel"
    assert "private.patel@example.test" not in repr(logs)


# ── every refusal: the envelope, the reference, one line ─────────────────────────────────────


@pytest.fixture
def no_codes(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def nothing(self: object, caller: Caller) -> frozenset[str]:
        return frozenset()

    monkeypatch.setattr(AppPermissionSource, "codes_for", nothing)
    yield


def test_403_envelope_reference_matches_request_id(
    real_app: FastAPI, mock_jwt_secret: str, monkeypatch: pytest.MonkeyPatch, no_codes: None
) -> None:
    @real_app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {}

    client = TestClient(real_app, raise_server_exceptions=False)
    headers = bearer(mock_jwt_secret)
    cookie_client = _with_cookie_login(real_app, CountingBackend(_db_customer()))

    def refusals() -> list[tuple[str, object]]:
        return [
            ("missing_permission", client.get("/requirements/config", headers=headers)),
            ("route_undeclared", client.get("/forgotten", headers=headers)),
            ("origin", cookie_client.post("/onboarding/save", json={})),
        ]

    with capture_logs() as logs:
        found = refusals()

        async def no_row(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
            return []

        monkeypatch.setattr(authz_wiring, "user_uids_by_email", no_row)
        found.append(("no_user_row", client.get("/me", headers=headers)))

    for name, response in found:
        assert response.status_code == 403, name  # type: ignore[attr-defined]
        body = response.json()  # type: ignore[attr-defined]
        assert body["error"]["code"] == "access_denied", name
        assert body["error"]["reference"] == response.headers["x-request-id"], name  # type: ignore[attr-defined]
    reasons = [e["reason"] for e in logs if e["event"] == "access_denied"]
    # One access_denied line per refusal, each with its reason (the undeclared route included).
    assert len(found) == len(reasons) == 4
    assert reasons[:2] == ["missing_permission", "route_undeclared"]
    assert reasons[3] == "no_user_row"


def test_an_anonymous_call_is_401_with_one_line(real_app: FastAPI) -> None:
    with capture_logs() as logs:
        response = TestClient(real_app, raise_server_exceptions=False).get("/requirements/config")
    assert response.status_code == 401
    assert [e["reason"] for e in logs if e["event"] == "auth_refused"] == ["no_credentials"]


# ── a staff member who lost every role ───────────────────────────────────────────────────────


def test_a_staff_member_with_no_role_left_is_not_treated_as_having_permissions(
    real_app: FastAPI,
) -> None:
    """SessionCoreBackend answers ``is_internal=False`` for a staff row that holds no permission:
    the Caller is then no staff member, and the database gives them nothing, so every @requires
    route refuses them (``/me`` still answers)."""
    staff_without_roles = AuthContext(
        user_id="staff",
        org_id="",
        email="",
        groups=[],
        is_internal=False,
        user_uid=uuid.UUID("00000000-0000-0000-0000-00000000c0de"),
    )
    asked: list[Caller] = []

    async def codes(self: object, caller: Caller) -> frozenset[str]:
        asked.append(caller)
        return frozenset()  # what load_permission_codes reads for them (tested on PostgreSQL)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(AppPermissionSource, "codes_for", codes)
        client = _with_cookie_login(real_app, CountingBackend(staff_without_roles))
        assert client.get("/customers").status_code == 403
        assert client.get("/requirements/config").status_code == 403
    assert asked and asked[0].user_type == "external"


def test_the_resolver_refuses_a_zero_timeout() -> None:
    with pytest.raises(ValueError):
        CustomerCallerResolver(lookup_timeout=0)


def test_an_interceptor_replaced_in_dependency_overrides_stops_the_start(real_app: FastAPI) -> None:
    real_app.dependency_overrides[_interceptor(real_app)] = lambda: None
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(real_app, docs_ok=True)
