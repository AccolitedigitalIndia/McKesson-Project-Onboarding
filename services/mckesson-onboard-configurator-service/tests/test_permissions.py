"""Who may configure: ``configurator.access`` held by the person the staff BFF names.

The guard is the real ``needs_any`` dependency over the real routes; only the lookup is replaced
(its own test is ``test_identity``). No database is reached: a call past the guard fails in the
session, which is a 500, never a 403."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_session
from app.main import create_app

BFF_KEY = "b" * 24
ACTOR = str(uuid.uuid4())


class Directory:
    def __init__(self, granted: set[str] | Exception) -> None:
        self.granted = granted

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        if isinstance(self.granted, Exception):
            raise self.granted
        return frozenset(self.granted)


def _client(granted: set[str] | Exception, **settings: bool) -> Iterator[TestClient]:
    app = create_app(
        Settings(
            database_url="postgresql://x@localhost:1/none",
            service_tokens={"bff-internal": BFF_KEY, "workflow-runner": "r" * 24},
            **settings,
        ),
        identity=Directory(granted),
    )

    async def no_database() -> Any:
        yield object()

    app.dependency_overrides[get_session] = no_database
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def _get(client: TestClient, actor: str | None = ACTOR) -> int:
    headers = {"x-service-token": BFF_KEY, **({} if actor is None else {"x-actor-uid": actor})}
    return client.get("/configurator/workflows", headers=headers).status_code


@pytest.mark.parametrize(
    "granted", [set(), {"roles.manage"}, {"queue.view_own", "wf_runner.access"}]
)
def test_any_other_permission_is_refused(granted: set[str]) -> None:
    (client,) = _client(granted)
    assert _get(client) == 403


def test_configurator_access_opens_the_workflow_definition() -> None:
    (client,) = _client({"configurator.access"})
    assert _get(client) not in (400, 401, 403, 503)


def test_a_call_with_no_person_is_refused_unless_the_dev_actor_is_on() -> None:
    (client,) = _client({"configurator.access"})
    assert _get(client, actor=None) == 400
    (dev,) = _client({"configurator.access"}, allow_dev_actor=True)
    assert _get(dev, actor=None) not in (400, 401, 403, 503)


def test_an_actor_that_is_not_an_id_is_refused() -> None:
    (client,) = _client({"configurator.access"})
    assert _get(client, actor="not-a-uid") == 400


def test_a_user_service_that_cannot_answer_is_a_503_never_an_allow() -> None:
    (client,) = _client(RuntimeError("down"))
    assert _get(client) == 503
