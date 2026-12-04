"""A direct API call meets the same checks as one from a BFF (Epic E5, MPL-351: AC5).

Every route that is not public is called the way a script would call it, with no credential, a
wrong one, an empty one, the actor header alone, a user's bearer token in place of the service
credential, and a header that only looks like the credential. The routes are read from the app, so
a route added tomorrow is covered without anyone remembering to write its test.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

SECRET = "s" * 24
UID = "11111111-1111-1111-1111-111111111111"


def _app() -> Any:
    return create_app(
        Settings(
            database_url="postgresql://u:p@localhost:1/none",
            service_tokens={"bff-internal": SECRET},
        )
    )


def _routes() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for entry in _entries(_app().routes):
        route = entry.api
        if route is None:
            continue
        declared = declaration_of(route.endpoint)
        if declared is not None and declared.kind == "public":
            continue
        path = re.sub(r"\{[^}]+\}", UID, entry.path)
        found.extend((method, path) for method in sorted(route.methods))
    return sorted(found)


ROUTES = _routes()


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(_app(), raise_server_exceptions=False)


def test_the_routes_were_found() -> None:
    assert len(ROUTES) >= 25  # the real routes, not an empty list that would pass every test
    assert ("GET", "/users") in ROUTES
    assert ("POST", "/user-groups") in ROUTES


@pytest.mark.parametrize(("method", "path"), ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"x-service-token": "wrong"},
        {"x-service-token": ""},
        {"x-service-token": SECRET[:-1]},  # one character short
        {"x-service-token": SECRET + "x"},  # one character too long
        {"x-service-token": SECRET.upper()},
        {"x-actor-uid": UID},  # attribution is not authentication
        {"authorization": f"Bearer {SECRET}"},  # the right value in the wrong header
        {"authorization": "Bearer a-users-token"},
        {"x-forwarded-service-token": SECRET},
    ],
    ids=[
        "none",
        "wrong",
        "empty",
        "short",
        "long",
        "wrong-case",
        "actor-only",
        "secret-as-bearer",
        "user-bearer",
        "lookalike-header",
    ],
)
def test_a_call_without_the_service_credential_is_401(
    client: TestClient, method: str, path: str, headers: dict[str, str]
) -> None:
    response = client.request(method, path, headers=headers, json={} if method != "GET" else None)
    assert response.status_code == 401
    assert response.json() == {
        "code": "unauthorized",
        "message": "A valid service token is required",
    }


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_the_credential_in_the_query_string_does_not_count(
    client: TestClient, method: str, path: str
) -> None:
    response = client.request(
        method, path, params={"x-service-token": SECRET, "service_token": SECRET}
    )
    assert response.status_code == 401


def test_the_right_credential_is_not_refused_at_the_door(client: TestClient) -> None:
    """The same kind of call with the credential gets past it, so the 401s above mean something."""
    response = client.get("/users/not-a-uid", headers={"x-service-token": SECRET})
    assert response.status_code != 401  # 422: the uid is not a uid


def test_only_health_and_ready_answer_without_a_credential(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code in (200, 503)  # 503: no database in this test
