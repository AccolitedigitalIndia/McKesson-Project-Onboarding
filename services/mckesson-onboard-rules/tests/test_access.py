"""Who may call, and as whom: the service key, the actor, and the permissions behind it."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from onboard_rules.deps import ActorAccess

from .conftest import (
    ALEX,
    BFF_KEY,
    DISABLED,
    MCP_KEY,
    READER,
    UNKNOWN,
    ClientFactory,
    fake_loader,
    headers,
    make_test_settings,
)
from .rule_samples import rule_text

CREATE = {"content": rule_text()}


def test_health_needs_no_key(bare_client: TestClient) -> None:
    assert bare_client.get("/health").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/rules"), ("GET", "/catalog"), ("GET", "/rules/x"), ("POST", "/rules")],
)
def test_no_key_is_refused(bare_client: TestClient, method: str, path: str) -> None:
    r = bare_client.request(method, path, json=CREATE if method == "POST" else None)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_wrong_key_is_refused(bare_client: TestClient) -> None:
    r = bare_client.get("/rules", headers=headers(READER, "x" * 32))
    assert r.status_code == 401


def test_unset_keys_refuse_every_call(make_client: ClientFactory) -> None:
    client = make_client(make_test_settings({}))
    # even a key that would be valid elsewhere, and a known actor
    for key in (MCP_KEY, BFF_KEY, None):
        assert client.get("/rules", headers=headers(READER, key)).status_code == 401
    assert client.get("/health").status_code == 200


def test_a_key_opens_only_its_own_routes(client: TestClient) -> None:
    # the MCP server (Claude) can never approve or reject, whoever it names as the actor
    for action, body in (
        ("approve", {"effective_date": "2026-12-01"}),
        ("reject", {"reason": "x"}),
    ):
        r = client.post(f"/rules/x/{action}", json=body, headers=headers(READER, MCP_KEY))
        assert r.status_code == 403


def test_actor_is_required_and_must_be_a_uid(bare_client: TestClient) -> None:
    assert bare_client.get("/rules", headers=headers(None)).status_code == 400
    bad = {"X-Service-Token": MCP_KEY, "X-Actor-Uid": "alex"}
    assert bare_client.get("/rules", headers=bad).status_code == 400


def test_unknown_or_disabled_actor_is_refused_not_the_system_user(client: TestClient) -> None:
    for actor in (UNKNOWN, DISABLED, uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")):
        r = client.post("/rules", json=CREATE, headers=headers(actor))
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "access_denied"
    assert client.get("/rules", headers=headers(UNKNOWN)).status_code == 403


def test_reader_cannot_write(client: TestClient) -> None:
    assert client.post("/rules", json=CREATE, headers=headers(READER)).status_code == 403


def test_author_can_write_but_not_review(client: TestClient) -> None:
    assert client.post("/rules", json=CREATE, headers=headers(ALEX)).status_code == 201
    r = client.post("/rules/test-path/reject", json={"reason": "x"}, headers=headers(ALEX, BFF_KEY))
    assert r.status_code == 403


def test_failed_permission_lookup_is_503_never_an_allow(make_client: ClientFactory) -> None:
    client = make_client()

    async def broken(user_uid: uuid.UUID) -> ActorAccess:
        raise ConnectionError("database down")

    client.app.state.permission_loader = broken  # type: ignore[attr-defined]
    r = client.get("/rules", headers=headers(READER))
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable"
    client.app.state.permission_loader = fake_loader  # type: ignore[attr-defined]
    assert client.get("/rules", headers=headers(READER)).status_code == 200


def test_permissions_are_read_on_every_call(client: TestClient) -> None:
    calls: list[uuid.UUID] = []

    async def counting(user_uid: uuid.UUID) -> ActorAccess:
        calls.append(user_uid)
        return await fake_loader(user_uid)

    client.app.state.permission_loader = counting  # type: ignore[attr-defined]
    client.get("/rules", headers=headers(READER))
    client.get("/rules", headers=headers(READER))
    assert calls == [READER, READER]


def test_docs_are_off(bare_client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert bare_client.get(path).status_code in (401, 403, 404)
