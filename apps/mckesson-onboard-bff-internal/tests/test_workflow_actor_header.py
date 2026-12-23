"""Every call to the worker or the configurator-service names the signed-in person (never the
browser's word, never nobody), because the configurator-service runs a call with no actor as the
system user. No database: ``_call`` is driven directly over a stand-in transport."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.routes.workflow import ACTOR_HEADER, _call

PERSON = uuid.uuid4()


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://worker.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", "w" * 24)
    monkeypatch.setenv("CONFIGURATOR_SERVICE_URL", "http://configurator.test")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKEN", "c" * 24)


def _client(seen: list[httpx.Request]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _staff(user_uid: Any) -> Any:
    return SimpleNamespace(user_uid=user_uid, tenant_uids=[])


@pytest.mark.parametrize("configurator", [True, False])
async def test_the_signed_in_person_is_always_the_actor(configurator: bool) -> None:
    seen: list[httpx.Request] = []
    async with _client(seen) as client:
        await _call(client, _staff(PERSON), "GET", "/x", route="t", configurator=configurator)
    assert seen[0].headers[ACTOR_HEADER.lower()] == str(PERSON)
    assert seen[0].url.host == ("configurator.test" if configurator else "worker.test")


@pytest.mark.parametrize("configurator", [True, False])
@pytest.mark.parametrize("missing", [None, ""])
async def test_a_call_with_no_person_is_never_sent(configurator: bool, missing: Any) -> None:
    seen: list[httpx.Request] = []
    async with _client(seen) as client:
        with pytest.raises(RuntimeError):
            await _call(client, _staff(missing), "GET", "/x", route="t", configurator=configurator)
    assert seen == []


def _request(body: bytes) -> Any:
    async def read() -> bytes:
        return body

    return SimpleNamespace(body=read)


async def test_a_case_action_is_relayed_without_the_browsers_actor() -> None:
    import json

    from app.routes.workflow import SCOPE_HEADER, case_action

    case = uuid.uuid4()
    tenant = uuid.uuid4()
    staff = SimpleNamespace(user_uid=PERSON, tenant_uids=[tenant])
    seen: list[httpx.Request] = []
    body = {"action": "hold", "reason": "customer_request", "actor": "someone else"}
    async with _client(seen) as client:
        out = await case_action(case, _request(json.dumps(body).encode()), staff, client)
    assert out.status_code == 200
    assert seen[0].method == "POST"
    assert seen[0].url.path == f"/cases/{case}/actions"
    assert json.loads(seen[0].content) == {"action": "hold", "reason": "customer_request"}
    assert seen[0].headers[ACTOR_HEADER.lower()] == str(PERSON)
    assert seen[0].headers[SCOPE_HEADER.lower()] == str(tenant)


async def test_a_bad_case_action_body_never_reaches_the_worker() -> None:
    from app.routes.workflow import case_action
    from fastapi import HTTPException

    seen: list[httpx.Request] = []
    async with _client(seen) as client:
        for raw in (b"[1]", b"{"):
            with pytest.raises(HTTPException) as err:
                await case_action(uuid.uuid4(), _request(raw), _staff(PERSON), client)
            assert err.value.status_code == 422
    assert seen == []


def test_the_case_action_route_admits_any_permission_of_the_actions() -> None:
    from app.routes.workflow import ACT_PERMISSIONS, CASE_ACTION_PERMISSIONS, case_action
    from authz_core import declaration_of

    assert CASE_ACTION_PERMISSIONS == (*ACT_PERMISSIONS, "case.hold", "case.cancel")
    declaration = declaration_of(case_action)
    assert declaration is not None
    assert declaration.kind == "any"
    assert set(declaration.codes) == set(CASE_ACTION_PERMISSIONS)
