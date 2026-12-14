"""Who the Runner admits: the administrator, and the dev/QA-only wf_runner permission.

The guard is the real ``needs_any(*RUNNER)`` dependency; only the permission lookup is replaced."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from authz_core import Caller
from authz_core.interceptor import CALLER_STATE
from mckesson_logging import AccessDenied

from app.callers import BFF_INTERNAL
from app.deps import needs_any
from app.permissions import RUNNER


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
