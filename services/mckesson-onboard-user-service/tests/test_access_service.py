"""AccessService: what it logs and when. The repository is mocked, so no database is needed.

A structured log event is written after a real success only (a delete that found nothing, or a
404, writes nothing). It carries ids, field names and ``duration_ms``, never values, and context
goes in fields rather than in the event name.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import create_autospec

import pytest
from mckesson_db.constants import RoleType

from app.access_repository import AccessRepository, PermissionSetResult, RevokedAssignment
from app.access_service import AccessService
from app.errors import RoleHasNoPermissionsError
from testing.helpers import events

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


async def test_creating_a_permission_and_a_group_is_logged_by_id(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.create_permission.return_value = SimpleNamespace(uid=UID)
    repo.create_group.return_value = SimpleNamespace(uid=OTHER)

    await service.create_permission("t.read", "secret words", True, None)
    await service.create_group("t.role", RoleType.INTERNAL, "secret words", True, None)

    assert events(logs) == [
        {"event": "permission_created", "permission_uid": UID},
        {"event": "group_created", "group_uid": OTHER, "role_type": "internal"},
    ]
    assert "secret words" not in repr(logs)


async def test_updates_log_field_names_only_and_nothing_for_unknown_or_empty(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.update_permission.return_value = SimpleNamespace(uid=UID)
    repo.update_group.return_value = SimpleNamespace(uid=UID)
    await service.update_permission(UID, {"is_active": False, "description": "secret"}, None)
    await service.update_group(UID, {"group_name": "secret"}, None)
    assert events(logs) == [
        {
            "event": "permission_updated",
            "permission_uid": UID,
            "fields": ["description", "is_active"],
        },
        {"event": "group_updated", "group_uid": UID, "fields": ["group_name"]},
    ]
    assert "secret" not in repr(logs)

    logs.clear()
    await service.update_permission(UID, {}, None)  # empty PATCH
    repo.update_group.return_value = None
    await service.update_group(UID, {"group_name": "x"}, None)  # unknown
    assert logs == []


@pytest.mark.parametrize(
    ("method", "event", "field"),
    [
        ("deactivate_permission", "permission_deactivated", "permission_uid"),
        ("deactivate_group", "group_deactivated", "group_uid"),
    ],
)
async def test_deactivations_are_logged_only_when_something_was_deactivated(
    service: AccessService,
    repo: Any,
    logs: list[dict[str, Any]],
    method: str,
    event: str,
    field: str,
) -> None:
    getattr(repo, method).return_value = False
    assert await getattr(service, method)(UID, ACTOR) is False
    assert logs == []

    getattr(repo, method).return_value = True
    assert await getattr(service, method)(UID, ACTOR) is True
    assert events(logs) == [{"event": event, field: UID, "actor_uid": ACTOR}]


async def test_group_permission_add_and_remove_are_logged_on_success_only(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.add_group_permission.return_value = None
    repo.remove_group_permission.return_value = False
    await service.add_group_permission(GROUP, UID, None)
    await service.remove_group_permission(GROUP, UID, None)
    assert logs == []

    repo.add_group_permission.return_value = SimpleNamespace()
    repo.remove_group_permission.return_value = True
    await service.add_group_permission(GROUP, UID, None)
    await service.remove_group_permission(GROUP, UID, None)
    assert events(logs) == [
        {"event": "group_permission_added", "group_uid": GROUP, "permission_uid": UID},
        {"event": "group_permission_deactivated", "group_uid": GROUP, "permission_uid": UID},
    ]


async def test_setting_a_roles_permissions_logs_how_many_were_added_and_removed(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    rows = [SimpleNamespace(), SimpleNamespace()]
    repo.set_group_permissions.return_value = PermissionSetResult(rows, added=2, removed=1)

    assert await service.set_group_permissions(GROUP, [UID, OTHER], None) == rows

    assert events(logs) == [
        {"event": "group_permissions_set", "group_uid": GROUP, "added": 2, "removed": 1}
    ]


async def test_setting_permissions_of_an_unknown_role_is_none_and_silent(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.set_group_permissions.return_value = None

    assert await service.set_group_permissions(GROUP, [UID], None) is None
    assert logs == []


async def test_assigning_a_role_is_logged_with_ids_and_actor(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.assign.return_value = SimpleNamespace(uid=UID)

    await service.assign(USER, GROUP, TENANT, ACTOR)

    assert events(logs) == [
        {
            "event": "role_assigned",
            "user_uid": USER,
            "group_uid": GROUP,
            "tenant_uid": TENANT,
            "actor_uid": ACTOR,
        }
    ]


async def test_a_refused_assignment_is_not_logged_as_assigned(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    """AC6: the repository refuses a role with no permission; nothing saved, nothing logged."""
    repo.assign.side_effect = RoleHasNoPermissionsError()

    with pytest.raises(RoleHasNoPermissionsError):
        await service.assign(USER, GROUP, TENANT, ACTOR)

    assert events(logs) == []


async def test_revoking_logs_the_ids_the_repository_reports_it_deactivated(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    repo.revoke.return_value = RevokedAssignment(USER, GROUP, TENANT)

    assert await service.revoke(UID, ACTOR) is True

    assert events(logs) == [
        {
            "event": "role_assignment_deactivated",
            "user_uid": USER,
            "group_uid": GROUP,
            "tenant_uid": TENANT,
            "actor_uid": ACTOR,
        }
    ]


async def test_revoking_an_assignment_that_is_not_there_is_false_and_silent(
    service: AccessService, repo: Any, logs: list[dict[str, Any]]
) -> None:
    """Also the loser of two simultaneous revokes: its update matched nothing."""
    repo.revoke.return_value = None

    assert await service.revoke(UID, ACTOR) is False
    assert logs == []


async def test_revoke_is_one_repository_call_not_a_read_then_an_update(
    service: AccessService, repo: Any
) -> None:
    repo.revoke.return_value = RevokedAssignment(USER, GROUP, TENANT)

    await service.revoke(UID, ACTOR)

    repo.get_assignment.assert_not_called()
    repo.revoke.assert_awaited_once_with(UID, ACTOR)


async def test_reads_pass_straight_through(service: AccessService, repo: Any) -> None:
    repo.access.return_value = (["Admin"], ["users.read"])
    repo.list_permissions.return_value = ([], 0)

    assert await service.access(USER, TENANT) == (["Admin"], ["users.read"])
    assert await service.list_permissions(q=None, is_active=None, limit=50, offset=0) == ([], 0)
    repo.access.assert_awaited_once_with(USER, TENANT)
