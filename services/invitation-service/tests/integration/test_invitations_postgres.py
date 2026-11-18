"""POST /invitations against real PostgreSQL with a scripted Okta."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

Handler = Callable[[httpx.Request], httpx.Response]


def happy(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/lifecycle/activate"):
        return httpx.Response(200, json={})
    return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})


def exists(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        400, json={"errorCode": "E0000001", "errorCauses": [{"errorSummary": "already exists"}]}
    )


def rows(db_runner: Callable[..., Any]) -> list[tuple[str, str | None, str]]:
    async def q(conn: AsyncConnection) -> list[tuple[str, str | None, str]]:
        result = await conn.execute(text("SELECT email, okta_user_id, status FROM invitations"))
        return [(r[0], r[1], r[2]) for r in result]

    out: list[tuple[str, str | None, str]] = db_runner(q)
    return out


def test_happy_path_stages_activates_and_records(
    client: TestClient,
    okta_handler: dict[str, Handler],
    okta_calls: list[httpx.Request],
    db_runner: Callable[..., Any],
) -> None:
    okta_handler["fn"] = happy
    response = client.post("/invitations", json={"email": "Dr.Patel@Example.com"})

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "active"
    assert body["okta_user_id"] == "00u1"
    assert body["activated_at"] is not None
    assert [
        (c.method, c.url.path, c.url.params.get("activate"), c.url.params.get("sendEmail"))
        for c in okta_calls
    ] == [
        ("POST", "/api/v1/users", "false", None),
        ("POST", "/api/v1/users/00u1/lifecycle/activate", None, "true"),
    ]
    # EmailStr normalizes the domain to lowercase; the local part keeps its case.
    assert rows(db_runner) == [("Dr.Patel@example.com", "00u1", "active")]


def test_second_invite_for_same_email_is_409_case_insensitive(
    client: TestClient, okta_handler: dict[str, Handler], okta_calls: list[httpx.Request]
) -> None:
    okta_handler["fn"] = happy
    assert client.post("/invitations", json={"email": "a@b.com"}).status_code == 201
    calls_after_first = len(okta_calls)
    assert client.post("/invitations", json={"email": "A@B.com"}).status_code == 409
    assert len(okta_calls) == calls_after_first  # Okta not touched again


def test_activation_failure_leaves_staged_row_and_retry_resumes(
    client: TestClient,
    okta_handler: dict[str, Handler],
    okta_calls: list[httpx.Request],
    db_runner: Callable[..., Any],
) -> None:
    def activate_fails(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lifecycle/activate"):
            return httpx.Response(500, json={})
        return happy(request)

    okta_handler["fn"] = activate_fails
    assert client.post("/invitations", json={"email": "a@b.com"}).status_code == 502
    assert rows(db_runner) == [("a@b.com", "00u1", "staged")]

    okta_handler["fn"] = happy
    okta_calls.clear()
    response = client.post("/invitations", json={"email": "a@b.com"})
    assert response.status_code == 201
    assert response.json()["status"] == "active"
    # Resumed: no second user created.
    assert [c.url.path for c in okta_calls] == ["/api/v1/users/00u1/lifecycle/activate"]


def test_okta_create_failure_leaves_no_row(
    client: TestClient, okta_handler: dict[str, Handler], db_runner: Callable[..., Any]
) -> None:
    okta_handler["fn"] = lambda _: httpx.Response(401, json={"errorCode": "E0000011"})
    assert client.post("/invitations", json={"email": "a@b.com"}).status_code == 502
    assert rows(db_runner) == []


def test_login_owned_by_active_okta_user_is_409_and_leaves_no_row(
    client: TestClient, okta_handler: dict[str, Handler], db_runner: Callable[..., Any]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00uX", "status": "ACTIVE"})
        return exists(request)

    okta_handler["fn"] = handler
    assert client.post("/invitations", json={"email": "a@b.com"}).status_code == 409
    assert rows(db_runner) == []


def test_existing_staged_okta_user_is_adopted(
    client: TestClient, okta_handler: dict[str, Handler], db_runner: Callable[..., Any]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00uS", "status": "STAGED"})
        if request.url.path.endswith("/lifecycle/activate"):
            return httpx.Response(200, json={})
        return exists(request)

    okta_handler["fn"] = handler
    assert client.post("/invitations", json={"email": "a@b.com"}).status_code == 201
    assert rows(db_runner) == [("a@b.com", "00uS", "active")]
