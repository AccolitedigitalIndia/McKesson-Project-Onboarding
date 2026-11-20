"""POST /invitations against real PostgreSQL with a scripted Okta."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

Handler = Callable[[httpx.Request], httpx.Response]
UNASSIGNED = "00000000-0000-0000-0000-000000000002"


def okta_ok(user_status: str = "STAGED") -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(("/lifecycle/activate", "/lifecycle/reactivate")):
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00u1", "status": user_status})
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    return handle


def okta_user_exists(user_status: str) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00u1", "status": user_status})
        if request.url.path.endswith(("/lifecycle/activate", "/lifecycle/reactivate")):
            return httpx.Response(200, json={})
        return httpx.Response(
            400,
            json={
                "errorCode": "E0000001",
                "errorCauses": [{"errorSummary": "login: already exists"}],
            },
        )

    return handle


def user_rows(db_runner: Callable[..., Any]) -> list[tuple[Any, ...]]:
    async def q(conn: AsyncConnection) -> list[tuple[Any, ...]]:
        result = await conn.execute(
            text(
                "SELECT u.email, u.status, u.user_type, u.tenant_uid::text, a.okta_login, "
                "a.okta_status, a.okta_activated_at IS NOT NULL, a.sync_state "
                'FROM onboard."user" u JOIN onboard.user_addon_info a ON a.user_uid = u.uid'
            )
        )
        return [tuple(r) for r in result]

    out: list[tuple[Any, ...]] = db_runner(q)
    return out


def test_invite_records_an_invited_user(
    client: TestClient,
    okta_handler: dict[str, Handler],
    okta_calls: list[httpx.Request],
    db_runner: Callable[..., Any],
) -> None:
    okta_handler["fn"] = okta_ok()
    response = client.post("/invitations", json={"email": "Dr.Patel@Example.com"})

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "invited"
    assert body["email"] == "Dr.Patel@example.com"
    assert [
        (c.method, c.url.path, c.url.params.get("activate"), c.url.params.get("sendEmail"))
        for c in okta_calls
    ] == [
        ("POST", "/api/v1/users", "false", None),
        ("POST", "/api/v1/users/00u1/lifecycle/activate", None, "true"),
    ]
    assert user_rows(db_runner) == [
        (
            "Dr.Patel@example.com",
            "invited",
            "external",
            UNASSIGNED,
            "Dr.Patel@example.com",
            "PROVISIONED",
            False,
            "synced",
        )
    ]


def test_inviting_a_signed_up_user_is_a_conflict(
    client: TestClient, okta_handler: dict[str, Handler], db_runner: Callable[..., Any]
) -> None:
    okta_handler["fn"] = okta_ok()
    client.post("/invitations", json={"email": "a@example.com"})

    async def sign_up(conn: AsyncConnection) -> None:  # what the customer app does on first sign-in
        await conn.execute(text("UPDATE onboard.\"user\" SET status = 'active'"))

    db_runner(sign_up)

    assert client.post("/invitations", json={"email": "A@example.com"}).status_code == 409


def test_retry_resends_to_a_provisioned_okta_user_without_duplicating_the_row(
    client: TestClient,
    okta_handler: dict[str, Handler],
    okta_calls: list[httpx.Request],
    db_runner: Callable[..., Any],
) -> None:
    # The first attempt reached Okta (and sent the email) but never recorded the user.
    okta_handler["fn"] = okta_user_exists("PROVISIONED")
    assert client.post("/invitations", json={"email": "a@example.com"}).status_code == 201
    assert client.post("/invitations", json={"email": "a@example.com"}).status_code == 201

    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in okta_calls)
    assert len(user_rows(db_runner)) == 1


def test_okta_failure_records_nothing(
    client: TestClient, okta_handler: dict[str, Handler], db_runner: Callable[..., Any]
) -> None:
    okta_handler["fn"] = lambda _: httpx.Response(500, json={})
    assert client.post("/invitations", json={"email": "a@example.com"}).status_code == 502
    assert user_rows(db_runner) == []
