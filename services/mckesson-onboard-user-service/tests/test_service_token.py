"""The service answers only callers that hold a service key (not /health and /ready)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

TOKEN = "t" * 24
ROUTES = [
    ("GET", "/users"),
    ("GET", "/auth-groups"),
    ("GET", "/auth-permissions"),
    ("GET", "/user-groups"),
    ("POST", "/user-groups"),
]


@pytest.fixture
def client() -> TestClient:
    app = create_app(
        Settings(
            database_url="postgresql://u:p@localhost:1/none", service_tokens={"bff-internal": TOKEN}
        )
    )
    return TestClient(app)


@pytest.mark.parametrize(("method", "path"), ROUTES)
@pytest.mark.parametrize("headers", [{}, {"x-service-token": "wrong"}, {"x-service-token": ""}])
def test_calls_without_the_right_token_are_401(
    client: TestClient, method: str, path: str, headers: dict[str, str]
) -> None:
    response = client.request(method, path, headers=headers, json={} if method == "POST" else None)
    assert response.status_code == 401
    assert response.json() == {
        "code": "unauthorized",
        "message": "A valid service token is required",
    }


def test_the_actor_header_alone_does_not_get_in(client: TestClient) -> None:
    response = client.post(
        "/user-groups",
        json={
            "user_uid": "1" * 8 + "-1111-1111-1111-" + "1" * 12,
            "group_uid": "1" * 8 + "-1111-1111-1111-" + "1" * 12,
        },
        headers={"x-actor-uid": "1" * 8 + "-1111-1111-1111-" + "1" * 12},
    )
    assert response.status_code == 401


def test_health_and_ready_need_no_token(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code in {200, 503}  # no database here: 503, but not 401
