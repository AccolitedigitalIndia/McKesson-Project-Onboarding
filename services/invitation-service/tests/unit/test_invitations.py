"""POST /invitationService against a scripted user-service and a scripted Okta."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from app.main import create_app
from fastapi.testclient import TestClient

from tests.conftest import SettingsFactory

UNASSIGNED = "00000000-0000-0000-0000-000000000002"
Handler = Callable[[httpx.Request], httpx.Response]


def user_json(
    email: str = "a@example.com", status: str = "invited", tenant: str = UNASSIGNED
) -> dict[str, Any]:
    return {
        "uid": str(uuid.uuid4()),
        "user_type": "external",
        "tenant_uids": [tenant],
        "email": email,
        "display_name": "A",
        "status": status,
        "created_at": "2026-11-20T10:00:00Z",
    }


class FakeUserService:
    """Scripts the user-service: who exists, and how a create is answered."""

    def __init__(self) -> None:
        self.existing: dict[str, Any] | None = None
        self.create_response: httpx.Response | None = None
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.method == "GET" and request.url.path == "/users":
            items = [self.existing] if self.existing else []
            return httpx.Response(200, json={"items": items, "total": len(items)})
        if request.method == "POST" and request.url.path == "/users":
            if self.create_response is not None:
                return self.create_response
            body = json.loads(request.content)
            return httpx.Response(
                201, json=user_json(body["email"], body["status"], body["tenant_uid"])
            )
        return httpx.Response(404, json={"code": "not_found", "message": "x"})

    def creates(self) -> list[dict[str, Any]]:
        return [
            json.loads(c.content)
            for c in self.calls
            if c.method == "POST" and c.url.path == "/users"
        ]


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


class Env:
    def __init__(
        self,
        client: TestClient,
        users: FakeUserService,
        okta_calls: list[httpx.Request],
        okta: dict[str, Handler],
    ) -> None:
        self.client, self.users, self.okta_calls, self.okta = client, users, okta_calls, okta

    def invite(self, **body: object) -> httpx.Response:
        return self.client.post("/invitationService", json={"email": "a@example.com", **body})


@pytest.fixture
def env(make_settings: SettingsFactory) -> Iterator[Env]:
    users = FakeUserService()
    okta_calls: list[httpx.Request] = []
    handlers: dict[str, Handler] = {"fn": okta_ok()}

    def okta(request: httpx.Request) -> httpx.Response:
        okta_calls.append(request)
        return handlers["fn"](request)

    app = create_app(
        make_settings(),
        okta_transport=httpx.MockTransport(okta),
        user_service_transport=httpx.MockTransport(users),
    )
    with TestClient(app) as client:
        yield Env(client, users, okta_calls, handlers)


def test_invite_records_an_invited_user_through_the_user_service_then_emails(env: Env) -> None:
    response = env.invite(email="Dr.Patel@Example.com")

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "invited"
    assert body["tenant_ids"] == [UNASSIGNED]
    assert env.users.creates() == [
        {
            "user_type": "external",
            "tenant_uid": UNASSIGNED,
            "email": "Dr.Patel@example.com",
            "display_name": "Dr.Patel Invitee",
            "status": "invited",
        }
    ]
    assert [(c.method, c.url.path) for c in env.okta_calls] == [
        ("POST", "/api/v1/users"),
        ("POST", "/api/v1/users/00u1/lifecycle/activate"),
    ]
    assert env.okta_calls[1].url.params.get("sendEmail") == "true"


def test_the_requested_tenant_is_passed_to_the_user_service(env: Env) -> None:
    tenant = str(uuid.uuid4())
    assert env.invite(tenant_id=tenant).status_code == 201
    assert env.users.creates()[0]["tenant_uid"] == tenant


def test_an_invalid_tenant_is_rejected_before_anything_is_sent_to_okta(env: Env) -> None:
    env.users.create_response = httpx.Response(
        422, json={"code": "tenant_mismatch", "message": "The tenant does not exist"}
    )
    response = env.invite(tenant_id=str(uuid.uuid4()))
    assert response.status_code == 422
    assert env.okta_calls == []


def test_an_address_that_already_has_an_account_is_a_conflict(env: Env) -> None:
    env.users.existing = user_json(status="active")
    assert env.invite().status_code == 409
    assert env.users.creates() == []
    assert env.okta_calls == []


def test_inviting_an_invited_address_again_resends_without_creating_another_user(
    env: Env,
) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert env.invite().status_code == 201

    assert env.users.creates() == []
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)


def test_an_okta_failure_answers_502(env: Env) -> None:
    env.okta["fn"] = lambda _: httpx.Response(500, json={})
    assert env.invite().status_code == 502


def test_an_address_owned_by_an_active_okta_user_is_a_conflict(env: Env) -> None:
    env.okta["fn"] = okta_user_exists("ACTIVE")
    assert env.invite().status_code == 409


def test_a_user_service_failure_answers_502_and_nothing_reaches_okta(env: Env) -> None:
    env.users.create_response = httpx.Response(500, json={"code": "internal_error"})
    assert env.invite().status_code == 502
    assert env.okta_calls == []
