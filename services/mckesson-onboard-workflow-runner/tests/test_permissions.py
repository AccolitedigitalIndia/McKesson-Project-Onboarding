"""Who the Runner admits: the administrator, and the dev/QA-only wf_runner permission.

The guard is the real ``needs_any(*RUNNER)`` dependency; only the permission lookup is replaced."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from authz_core import Caller
from authz_core.interceptor import CALLER_STATE
from fastapi.testclient import TestClient
from mckesson_logging import AccessDenied

from app.callers import BFF_INTERNAL
from app.config import Settings
from app.db import get_session
from app.deps import needs_any
from app.main import create_app
from app.permissions import RUNNER
from testing.support import SERVICES


def _call(granted: set[str]) -> Any:
    async def loader(session: object, uid: uuid.UUID) -> set[str]:
        return granted

    request = SimpleNamespace(
        scope={},
        state=SimpleNamespace(),
        app=SimpleNamespace(state=SimpleNamespace(permission_loader=loader, test_ui_enabled=False)),
    )
    caller = Caller(
        user_uid=None,
        user_type=None,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id=None,
        trusted_service=True,
        service_name=BFF_INTERNAL,
    )
    setattr(request.state, CALLER_STATE, caller)
    check = needs_any(*RUNNER)
    return asyncio.run(check(request, object(), str(uuid.uuid4())))


def test_the_runner_admits_administrators_and_the_wf_runner_permission() -> None:
    assert set(RUNNER) == {"roles.manage", "wf_runner.access"}


@pytest.mark.parametrize("code", ["roles.manage", "wf_runner.access"])
def test_either_permission_opens_the_runner(code: str) -> None:
    assert _call({code}) is not None


@pytest.mark.parametrize(
    "granted", [set(), {"queue.view_own"}, {"configurator.access", "task.reassign"}]
)
def test_any_other_permission_is_refused(granted: set[str]) -> None:
    with pytest.raises(AccessDenied):
        _call(granted)


# --- through the real routes: what a person with only wf_runner.access can reach ----------------

_KEY = "k" * 24


def _http(granted: set[str]) -> Iterator[TestClient]:
    app = create_app(
        Settings(
            database_url="postgresql://x@localhost:1/none",
            service_tokens={"bff-internal": _KEY, "event-source": "e" * 24},
            test_ui_enabled=True,
            **SERVICES,
        )
    )

    async def loader(session: object, uid: uuid.UUID) -> set[str]:
        return granted

    async def no_database() -> Any:
        yield object()  # past the guard there is no real database: a 500, never a 403

    app.state.permission_loader = loader
    app.dependency_overrides[get_session] = no_database
    yield TestClient(app, raise_server_exceptions=False)


def _get(client: TestClient, path: str) -> int:
    headers = {"x-service-token": _KEY, "x-actor-uid": str(uuid.uuid4())}
    return client.get(path, headers=headers).status_code


def test_wf_runner_alone_is_refused_on_the_workflow_definition_but_not_on_the_runner_api() -> None:
    (client,) = _http({"wf_runner.access"})
    assert _get(client, "/configurator/workflows") == 403  # needs configurator.access
    assert _get(client, "/test-ui/api/workflows") != 403  # the Runner's own API is open to it


def test_the_administrator_role_alone_does_not_open_the_workflow_definition_either() -> None:
    (client,) = _http({"roles.manage"})
    assert _get(client, "/configurator/workflows") == 403
    assert _get(client, "/test-ui/api/workflows") != 403


def test_configurator_access_opens_the_workflow_definition() -> None:
    (client,) = _http({"configurator.access"})
    assert _get(client, "/configurator/workflows") != 403
    assert _get(client, "/test-ui/api/workflows") == 403  # and not the Runner's API
