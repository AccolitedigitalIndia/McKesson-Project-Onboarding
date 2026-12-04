"""AccessService: what it logs and when. The repository is mocked, so no database is needed.

A log line is written after a real success only (a delete that found nothing, or a 404, writes
nothing) and carries ids and field names, never values.
"""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import create_autospec

import pytest

from app.access_repository import AccessRepository, PermissionSetResult
from app.access_service import AccessService

UID = uuid.uuid4()
OTHER = uuid.uuid4()
USER = uuid.uuid4()
GROUP = uuid.uuid4()
TENANT = uuid.uuid4()
ACTOR = uuid.uuid4()


@pytest.fixture
def repo() -> Any:
    return create_autospec(AccessRepository, instance=True)


@pytest.fixture
def service(repo: Any) -> AccessService:
    return AccessService(repo)


@pytest.fixture(autouse=True)
def capture(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="user_service")


def lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "user_service"]


async def test_creating_a_permission_and_a_group_is_logged_by_id(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.create_permission.return_value = SimpleNamespace(uid=UID)
    repo.create_group.return_value = SimpleNamespace(uid=OTHER)

    await service.create_permission("t.read", "secret words", True, None)
    await service.create_group("t.role", "secret words", True, None)

    assert lines(caplog) == [
        f"permission_created permission_uid={UID}",
        f"group_created group_uid={OTHER}",
    ]
    assert "secret words" not in caplog.text


async def test_updates_log_field_names_only_and_nothing_for_unknown_or_empty(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.update_permission.return_value = SimpleNamespace(uid=UID)
    repo.update_group.return_value = SimpleNamespace(uid=UID)
    await service.update_permission(UID, {"is_active": False, "description": "secret"}, None)
    await service.update_group(UID, {"group_name": "secret"}, None)
    assert lines(caplog) == [
        f"permission_updated permission_uid={UID} fields=description,is_active",
        f"group_updated group_uid={UID} fields=group_name",
    ]
    assert "secret" not in caplog.text

    caplog.clear()
    await service.update_permission(UID, {}, None)  # empty PATCH
    repo.update_group.return_value = None
    await service.update_group(UID, {"group_name": "x"}, None)  # unknown
    assert lines(caplog) == []


@pytest.mark.parametrize(
    ("method", "repo_method", "event"),
    [
        ("delete_permission", "delete_permission", "permission_deleted permission_uid={}"),
        ("delete_group", "delete_group", "group_deleted group_uid={}"),
    ],
)
async def test_deletes_are_logged_only_when_something_was_deleted(
    service: AccessService,
    repo: Any,
    caplog: pytest.LogCaptureFixture,
    method: str,
    repo_method: str,
    event: str,
) -> None:
    getattr(repo, repo_method).return_value = False
    assert await getattr(service, method)(UID) is False
    assert lines(caplog) == []

    getattr(repo, repo_method).return_value = True
    assert await getattr(service, method)(UID) is True
    assert lines(caplog) == [event.format(UID)]


async def test_group_permission_add_and_remove_are_logged_on_success_only(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.add_group_permission.return_value = None
    repo.remove_group_permission.return_value = False
    await service.add_group_permission(GROUP, UID, None)
    await service.remove_group_permission(GROUP, UID)
    assert lines(caplog) == []

    repo.add_group_permission.return_value = SimpleNamespace()
    repo.remove_group_permission.return_value = True
    await service.add_group_permission(GROUP, UID, None)
    await service.remove_group_permission(GROUP, UID)
    assert lines(caplog) == [
        f"group_permission_added group_uid={GROUP} permission_uid={UID}",
        f"group_permission_removed group_uid={GROUP} permission_uid={UID}",
    ]


async def test_setting_a_roles_permissions_logs_how_many_were_added_and_removed(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [SimpleNamespace(), SimpleNamespace()]
    repo.set_group_permissions.return_value = PermissionSetResult(rows, added=2, removed=1)

    assert await service.set_group_permissions(GROUP, [UID, OTHER], None) == rows

    assert lines(caplog) == [f"group_permissions_set group_uid={GROUP} added=2 removed=1"]


async def test_setting_permissions_of_an_unknown_role_is_none_and_silent(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.set_group_permissions.return_value = None

    assert await service.set_group_permissions(GROUP, [UID], None) is None
    assert lines(caplog) == []


async def test_assigning_a_role_is_logged_with_ids_and_actor(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.assign.return_value = SimpleNamespace(uid=UID)

    await service.assign(USER, GROUP, TENANT, ACTOR)

    assert lines(caplog) == [
        f"role_assigned user_uid={USER} group_uid={GROUP} tenant_uid={TENANT} actor_uid={ACTOR}"
    ]


async def test_revoking_logs_the_ids_of_the_assignment_that_was_deleted(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.get_assignment.return_value = SimpleNamespace(
        user_uid=USER, group_uid=GROUP, tenant_uid=TENANT
    )
    repo.revoke.return_value = True

    assert await service.revoke(UID, ACTOR) is True

    assert lines(caplog) == [
        f"role_revoked user_uid={USER} group_uid={GROUP} tenant_uid={TENANT} actor_uid={ACTOR}"
    ]


async def test_revoking_an_unknown_assignment_is_false_logs_nothing_and_deletes_nothing(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    repo.get_assignment.return_value = None

    assert await service.revoke(UID, ACTOR) is False

    repo.revoke.assert_not_called()
    assert lines(caplog) == []


async def test_revoke_that_loses_a_race_logs_nothing(
    service: AccessService, repo: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The row was there at the first read and gone at the delete: not our revoke, no line."""
    repo.get_assignment.return_value = SimpleNamespace(
        user_uid=USER, group_uid=GROUP, tenant_uid=TENANT
    )
    repo.revoke.return_value = False

    assert await service.revoke(UID, ACTOR) is False
    assert lines(caplog) == []


async def test_reads_pass_straight_through(service: AccessService, repo: Any) -> None:
    repo.access.return_value = (["Admin"], ["users.read"])
    repo.list_permissions.return_value = ([], 0)

    assert await service.access(USER, TENANT) == (["Admin"], ["users.read"])
    assert await service.list_permissions(q=None, is_active=None, limit=50, offset=0) == ([], 0)
    repo.access.assert_awaited_once_with(USER, TENANT)
