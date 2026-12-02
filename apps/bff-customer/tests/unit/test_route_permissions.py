"""What every route of the customer API declares, checked against the permission matrix (MPL-351).

The database-backed suites (tests/integration/test_role_matrix_routes.py) test the matrix itself,
but they skip without TEST_DATABASE_URL, and most of this suite stands in for the permission read.
These tests need no database, so a wrong or misspelt code in a `@requires` fails the ordinary run:

* every code a route declares is a permission of the matrix, and some role holds it;
* a signed-in caller holding no permission is refused (403) on every route that declares codes;
* a caller holding exactly a route's codes gets past the interceptor on that route.
"""

from __future__ import annotations

import re
import time
import uuid

import jwt
import pytest
from app import authz_wiring
from app.limiter import limiter
from app.main import create_app
from app.routes.onboarding import ACTION_PERMISSION
from authz_core import declaration_of
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from mckesson_db.permission_matrix import ACTIONS, ROLES

SECRET = "route-permissions-test-secret-0123456789"


def _routes(app: FastAPI) -> list[tuple[APIRoute, str, tuple[str, ...]]]:
    """(route, kind, codes) for every route that declares permission codes."""
    found = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        declaration = declaration_of(route.endpoint)
        if declaration is not None and declaration.kind in ("all", "any"):
            found.append((route, declaration.kind, declaration.codes))
    return found


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("MOCK_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", SECRET)
    limiter.reset()
    return create_app()


def test_the_routes_were_found(app: FastAPI) -> None:
    assert len(_routes(app)) >= 10  # the real routes, not an empty list that would pass everything


def test_every_declared_code_is_a_permission_of_the_matrix_that_some_role_holds(
    app: FastAPI,
) -> None:
    held = set().union(*ROLES.values())
    for route, _kind, codes in _routes(app):
        for code in codes:
            assert code in ACTIONS, (route.path, code)
            assert code in held, f"{route.path}: no role holds {code}"
    # The per-action codes of the reviewer action are matrix codes too.
    assert set(ACTION_PERMISSION.values()) <= set(ACTIONS)


def _bearer() -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": "user-route-permissions",
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": ["onboarding:user"],
        "email": "route-permissions@clinic.test",
        "org_id": "org-mock-001",
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}


def _serving(monkeypatch: pytest.MonkeyPatch, codes: frozenset[str]) -> None:
    """Stand in for the two database reads (a user row, and the codes it holds), nothing else."""

    async def lookup(_email: str, _user_type: str) -> list[uuid.UUID]:
        return [uuid.uuid5(uuid.NAMESPACE_DNS, "route-permissions")]

    async def held(self: object, caller: object) -> frozenset[str] | None:
        return codes

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", lookup)
    monkeypatch.setattr(authz_wiring.AppPermissionSource, "codes_for", held)


def _path(route: APIRoute) -> str:
    return re.sub(r"\{[^}]+\}", "x", route.path)


def test_a_caller_with_no_permission_is_refused_on_every_route_that_declares_codes(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serving(monkeypatch, frozenset())
    refused = {}
    with TestClient(app, raise_server_exceptions=False) as client:
        for route, _kind, _codes in _routes(app):
            for method in sorted(route.methods):
                refused[(method, route.path)] = client.request(
                    method, _path(route), headers=_bearer()
                ).status_code
    assert {k: v for k, v in refused.items() if v != 403} == {}


def test_a_caller_holding_exactly_a_routes_codes_gets_past_the_interceptor(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = {}
    with TestClient(app, raise_server_exceptions=False) as client:
        for route, kind, codes in _routes(app):
            # `all` needs every code; `any` needs one.
            _serving(monkeypatch, frozenset(codes if kind == "all" else codes[:1]))
            for method in sorted(route.methods):
                allowed[(method, route.path)] = client.request(
                    method, _path(route), headers=_bearer()
                ).status_code
    # Past the interceptor: whatever the handler then says (404, 422, 503 ...), not a refusal.
    assert {k: v for k, v in allowed.items() if v in (401, 403)} == {}
