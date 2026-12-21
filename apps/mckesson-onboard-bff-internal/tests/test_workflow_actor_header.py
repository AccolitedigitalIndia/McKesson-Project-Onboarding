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
