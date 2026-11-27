"""Deny by default: every route declares who may call it, and the permission matrix is enforced.

The guard is tested on a small app (declarations, fail-closed behaviour, logging) and on the real
app (every route declared; each role of the matrix reaches exactly the routes it should).
"""

from __future__ import annotations

import time

import jwt
import pytest
from app.auth import AuthContext
from app.authz import (
    AuthzConfigError,
    RouteAuthorization,
    assert_routes_declared,
    authenticated,
    mark_public,
    public,
    requires,
    requires_any,
)
from app.main import create_app
from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from mckesson_db.permission_matrix import ACTIONS, ROLES

# ── helpers ──────────────────────────────────────────────────────────────────────────────────


def bearer(secret: str, user: str = "alice", email: str = "alice@example.test") -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": user,
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": [],
        "email": email,
        "org_id": "org-1",
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


class FakeSource:
    """Permission codes by user id; a missing user has no row; `boom` makes the store fail."""

    def __init__(self) -> None:
        self.codes: dict[str, frozenset[str]] = {}
        self.boom = False

    async def codes_for(self, auth: AuthContext) -> frozenset[str] | None:
        if self.boom:
            raise RuntimeError("password=hunter2 is in this message")
        return self.codes.get(auth.user_id)


def make_app(source: FakeSource, enforce: bool = True) -> FastAPI:
    app = FastAPI()
    app.router.dependencies.append(
        Depends(RouteAuthorization(source=source, enforce_permissions=lambda: enforce))
    )
    router = APIRouter()

    @router.get("/open")
    @public
    async def open_route() -> dict[str, str]:
        return {"ok": "open"}

    @router.get("/me")
    @authenticated
    async def me() -> dict[str, str]:
        return {"ok": "me"}

    @router.get("/view")
    @requires("case.view")
    async def view() -> dict[str, str]:
        return {"ok": "view"}

    @router.get("/both")
    @requires("case.view", "case.edit")
    async def both() -> dict[str, str]:
        return {"ok": "both"}

    @router.get("/either")
    @requires_any("case.view", "case.edit")
    async def either() -> dict[str, str]:
        return {"ok": "either"}

    @router.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"ok": "should never be reached"}

    app.include_router(router)
    return app


class RecordingLog:
    """Stands in for the module's logger: one dict per event, whatever logging is set up."""

    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    def _record(self, level: str, event: str, **fields: object) -> None:
        self.events.append({"level": level, "event": event, **fields})

    def error(self, event: str, **fields: object) -> None:
        self._record("error", event, **fields)

    def warning(self, event: str, **fields: object) -> None:
        self._record("warning", event, **fields)

    def info(self, event: str, **fields: object) -> None:
        self._record("info", event, **fields)


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    from app import authz

    recording = RecordingLog()
    monkeypatch.setattr(authz, "log", recording)
    return recording.events


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def client(source: FakeSource) -> TestClient:
    return TestClient(make_app(source), raise_server_exceptions=False)


@pytest.fixture
def auth(mock_jwt_secret: str) -> dict[str, str]:
    return bearer(mock_jwt_secret)


# ── the declarations ─────────────────────────────────────────────────────────────────────────


def test_a_route_without_a_declaration_is_refused_even_with_a_sign_in(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.get("/forgotten", headers=auth).status_code == 403
    assert client.get("/forgotten").status_code == 403


def test_a_forgotten_route_is_logged_as_an_error(
    client: TestClient, logs: list[dict[str, object]]
) -> None:
    client.get("/forgotten")
    assert any(e["event"] == "route_undeclared" and e["route"] == "/forgotten" for e in logs)


def test_a_public_route_needs_nothing(client: TestClient) -> None:
    assert client.get("/open").status_code == 200


def test_a_route_that_needs_a_sign_in_is_401_without_one(client: TestClient) -> None:
    for path in ("/me", "/view", "/both", "/either"):
        assert client.get(path).status_code == 401, path


def test_an_authenticated_route_needs_no_permission(
    client: TestClient, source: FakeSource, auth: dict[str, str]
) -> None:
    source.codes["alice"] = frozenset()  # a user with no role yet still reaches it
    assert client.get("/me", headers=auth).status_code == 200


def test_the_permission_is_needed(
    client: TestClient, source: FakeSource, auth: dict[str, str]
) -> None:
    source.codes["alice"] = frozenset({"case.view"})
    assert client.get("/view", headers=auth).status_code == 200
    source.codes["alice"] = frozenset({"case.edit"})
    assert client.get("/view", headers=auth).status_code == 403


def test_every_listed_code_is_needed_for_requires(
    client: TestClient, source: FakeSource, auth: dict[str, str]
) -> None:
    source.codes["alice"] = frozenset({"case.view"})
    assert client.get("/both", headers=auth).status_code == 403
    source.codes["alice"] = frozenset({"case.view", "case.edit"})
    assert client.get("/both", headers=auth).status_code == 200


def test_one_listed_code_is_enough_for_requires_any(
    client: TestClient, source: FakeSource, auth: dict[str, str]
) -> None:
    source.codes["alice"] = frozenset({"case.edit"})
    assert client.get("/either", headers=auth).status_code == 200
    source.codes["alice"] = frozenset({"other"})
    assert client.get("/either", headers=auth).status_code == 403
    source.codes["alice"] = frozenset()
    assert client.get("/either", headers=auth).status_code == 403


def test_a_user_with_no_row_is_refused_not_allowed_on_a_guess(
    client: TestClient, auth: dict[str, str], logs: list[dict[str, object]]
) -> None:
    assert client.get("/view", headers=auth).status_code == 403
    assert any(e["event"] == "access_denied" and e["reason"] == "no_user_row" for e in logs)


def test_a_store_failure_is_503_and_never_an_allow(
    client: TestClient, source: FakeSource, auth: dict[str, str], logs: list[dict[str, object]]
) -> None:
    source.boom = True
    response = client.get("/view", headers=auth)
    assert response.status_code == 503
    failed = [e for e in logs if e["event"] == "permission_lookup_failed"]
    assert failed
    assert failed[0]["error"] == "RuntimeError"
    assert "hunter2" not in repr(logs)  # the exception message can hold secrets: type only


def test_a_denial_logs_a_reason_and_ids_but_never_the_token_or_the_email(
    client: TestClient,
    source: FakeSource,
    mock_jwt_secret: str,
    logs: list[dict[str, object]],
) -> None:
    headers = bearer(mock_jwt_secret, email="private.person@example.test")
    source.codes["alice"] = frozenset()
    assert client.get("/view", headers=headers).status_code == 403
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert denied
    assert denied[0]["reason"] == "missing_permission"
    assert denied[0]["required"] == ["case.view"]
    dump = repr(logs)
    assert "private.person" not in dump
    assert headers["Authorization"].split()[1] not in dump


def test_without_database_sessions_the_permission_codes_are_not_evaluated(
    source: FakeSource, auth: dict[str, str]
) -> None:
    """The documented gap: the declaration and the sign-in are still required, the codes are not."""
    client = TestClient(make_app(source, enforce=False), raise_server_exceptions=False)
    assert client.get("/view", headers=auth).status_code == 200
    assert client.get("/view").status_code == 401  # still needs a sign-in
    assert client.get("/forgotten", headers=auth).status_code == 403  # still deny by default


def test_declaring_nothing_or_twice_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        requires()
    with pytest.raises(ValueError):
        requires("")
    with pytest.raises(ValueError):
        requires_any()

    @public
    def one() -> None: ...

    with pytest.raises(ValueError):
        requires("a")(one)
    with pytest.raises(ValueError):
        authenticated(one)

    @requires("a")
    def two() -> None: ...

    with pytest.raises(ValueError):
        public(two)
    with pytest.raises(ValueError):
        requires_any("b")(two)


def test_the_order_of_the_decorators_does_not_matter(
    source: FakeSource, auth: dict[str, str]
) -> None:
    app = FastAPI()
    app.router.dependencies.append(
        Depends(RouteAuthorization(source=source, enforce_permissions=lambda: True))
    )

    @requires("case.view")  # above the route decorator
    @app.get("/ordered")
    async def ordered() -> dict[str, str]:
        return {}

    assert (
        TestClient(app).get("/ordered", headers=auth).status_code == 403
    )  # declared: not 403-by-default
    source.codes["alice"] = frozenset({"case.view"})
    assert TestClient(app).get("/ordered", headers=auth).status_code == 200


# ── the start-up check ───────────────────────────────────────────────────────────────────────


def test_a_clean_app_passes_the_startup_check(source: FakeSource) -> None:
    app = make_app(source)
    app.router.routes[:] = [r for r in app.routes if getattr(r, "path", "") != "/forgotten"]
    assert_routes_declared(app, docs_ok=True)


def test_an_undeclared_route_stops_the_start(source: FakeSource) -> None:
    with pytest.raises(AuthzConfigError, match="/forgotten"):
        assert_routes_declared(make_app(source), docs_ok=True)


def test_an_app_without_the_guard_stops_the_start() -> None:
    app = FastAPI()

    @app.get("/x")
    @public
    async def x() -> dict[str, str]:
        return {}

    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app, docs_ok=True)


def test_a_mounted_app_stops_the_start(source: FakeSource, tmp_path: object) -> None:
    app = make_app(source)
    app.router.routes[:] = [r for r in app.routes if getattr(r, "path", "") != "/forgotten"]
    app.mount("/static", StaticFiles(directory=str(tmp_path)))
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app, docs_ok=True)


def test_the_docs_routes_stop_the_start_unless_allowed(source: FakeSource) -> None:
    app = make_app(source)
    app.router.routes[:] = [
        r for r in app.routes if isinstance(r, APIRoute) and r.path != "/forgotten"
    ]
    app.router.routes.append(FastAPI().routes[0])  # /openapi.json: a plain Route
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app)


def test_a_replaced_guard_stops_the_start(source: FakeSource) -> None:
    app = make_app(source)
    app.router.routes[:] = [r for r in app.routes if getattr(r, "path", "") != "/forgotten"]
    guard = next(d.dependency for d in app.router.dependencies)
    app.dependency_overrides[guard] = lambda: None
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app, docs_ok=True)


def test_mark_public_declares_only_what_has_no_declaration(source: FakeSource) -> None:
    app = make_app(source)
    mark_public(app, paths=["/forgotten", "/view"], prefixes=["/nothing"])
    ro = {r.path: r for r in app.routes if isinstance(r, APIRoute)}
    from app.authz import PUBLIC_ATTR

    assert getattr(ro["/forgotten"].endpoint, PUBLIC_ATTR, False)
    assert not getattr(ro["/view"].endpoint, PUBLIC_ATTR, False)  # it had @requires: left alone


# ── the real app ─────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def real_app() -> FastAPI:
    return create_app()


def _api_routes(app: FastAPI) -> list[APIRoute]:
    return [r for r in app.routes if isinstance(r, APIRoute)]


def test_the_real_app_starts_only_if_every_route_is_declared(real_app: FastAPI) -> None:
    assert_routes_declared(real_app, docs_ok=True)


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


def test_no_data_route_is_public(real_app: FastAPI) -> None:
    from app.authz import PUBLIC_ATTR

    assert len(_api_routes(real_app)) >= 40  # the real routes, not an empty list
    for route in _api_routes(real_app):
        if route.path.startswith(PROTECTED_PREFIXES):
            assert not getattr(route.endpoint, PUBLIC_ATTR, False), route.path


def test_every_permission_code_a_route_names_is_in_the_matrix(real_app: FastAPI) -> None:
    from app.authz import REQUIRES_ANY_ATTR, REQUIRES_ATTR

    for route in _api_routes(real_app):
        for attr in (REQUIRES_ATTR, REQUIRES_ANY_ATTR):
            for code in getattr(route.endpoint, attr, ()) or ():
                assert code in ACTIONS, f"{route.path} names unknown permission {code}"


def _route(app: FastAPI, path: str, method: str) -> APIRoute:
    return next(r for r in _api_routes(app) if r.path == path and method in r.methods)


# What each role may reach, worked out from the matrix by hand (not from the decorators).
_STAFF = {r for r in ROLES if r not in ("primary", "secondary")}
_CUSTOMER = {"primary", "secondary"}
_EVERYONE = set(ROLES)
EXPECTED: dict[tuple[str, str], set[str]] = {
    ("GET", "/customers"): {"onboarding.team_lead", "credit.team_lead", "portal.admin"},
    ("GET", "/customer/cust-1"): _EVERYONE,
    ("GET", "/insights/cust-1"): _EVERYONE,
    ("GET", "/validation/cust-1"): _EVERYONE,
    ("GET", "/requirements/config"): _EVERYONE,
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
    real_app: FastAPI, mock_jwt_secret: str, role: str, method: str, path: str
) -> None:
    guard = next(
        d.dependency
        for d in real_app.router.dependencies
        if isinstance(d.dependency, RouteAuthorization)
    )
    source = FakeSource()
    source.codes[role] = ROLES[role]
    guard._source = source
    guard._enforce = lambda: True
    client = TestClient(real_app, raise_server_exceptions=False)
    response = client.request(method, path, headers=bearer(mock_jwt_secret, user=role))
    if role in EXPECTED[(method, path)]:
        assert response.status_code not in (401, 403), f"{role} should reach {method} {path}"
    else:
        assert response.status_code == 403, f"{role} must be refused {method} {path}"


def test_a_user_with_no_role_reaches_only_me(real_app: FastAPI, mock_jwt_secret: str) -> None:
    guard = next(
        d.dependency
        for d in real_app.router.dependencies
        if isinstance(d.dependency, RouteAuthorization)
    )
    source = FakeSource()
    source.codes["norole"] = frozenset()
    guard._source = source
    guard._enforce = lambda: True
    client = TestClient(real_app, raise_server_exceptions=False)
    headers = bearer(mock_jwt_secret, user="norole")
    for method, path in sorted(EXPECTED):
        assert client.request(method, path, headers=headers).status_code == 403, path
    assert client.get("/me", headers=headers).status_code != 403


def test_every_declared_data_route_is_in_the_matrix_table(real_app: FastAPI) -> None:
    """A new data route must be added to EXPECTED, so its role access is decided on purpose."""
    from app.authz import PUBLIC_ATTR

    covered = {
        (m, r.path)
        for r in _api_routes(real_app)
        for m in r.methods
        if not getattr(r.endpoint, PUBLIC_ATTR, False) and r.path != "/me"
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


# ── a denial on the cookie path says who it was (logging standard: idp_user_id) ───────────────


@pytest.mark.asyncio
async def test_the_cookie_path_puts_the_user_id_on_the_log_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import auth as auth_module
    from starlette.requests import Request

    context = AuthContext(
        user_id="user-x", org_id="", email="private@example.test", groups=[], idp_user_id="00uabc"
    )

    async def cookie_session(_request: object) -> AuthContext:
        return context

    seen: list[object] = []
    monkeypatch.setattr(auth_module, "optional_auth_context", cookie_session)
    monkeypatch.setattr(auth_module, "get_session_settings", lambda _r: None)
    monkeypatch.setattr(auth_module, "require_same_origin", lambda _r, _s: seen.append("checked"))

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/customer/cust-1",
        "headers": [],
        "path_params": {"customer_id": "cust-1"},
        "state": {"log_context": {}},
    }
    assert await auth_module.resolve_auth_context(Request(scope)) is context
    bound = scope["state"]["log_context"]  # type: ignore[index]
    assert bound["idp_user_id"] == "00uabc"
    assert bound["customer_id"] == "cust-1"
    assert "private@example.test" not in repr(bound)  # the id, never the email
    assert seen == ["checked"]
