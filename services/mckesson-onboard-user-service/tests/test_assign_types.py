"""A role goes to a person of its own kind (workflow v2.2 external teams).

`user_group.user_type` / `role_type` are the other half of the composite foreign keys, so the
repository reads what the user and the role really are and writes both together: external +
external is allowed, a mismatch is a 422 before the database is asked. No database here.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from mckesson_db.constants import RoleType, UserType

from app.access_repository import AccessRepository
from app.errors import ApiError

USER, GROUP, TENANT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def repository(user_type: str | None, role_type: str | None) -> tuple[AccessRepository, MagicMock]:
    session = MagicMock()
    # the user's type, the role's type, an earlier revoked assignment (none), then the role's
    # permission (the role holds one)
    session.scalar = AsyncMock(side_effect=[user_type, role_type, None, GROUP])
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    return AccessRepository(session), session


async def test_a_contact_gets_an_external_role_with_both_types_external() -> None:
    repo, session = repository(UserType.EXTERNAL, RoleType.EXTERNAL)
    row = await repo.assign(USER, GROUP, TENANT, None)
    assert (row.user_type, row.role_type) == (UserType.EXTERNAL, RoleType.EXTERNAL)
    session.add.assert_called_once_with(row)


async def test_a_customer_contact_role_needs_no_permission() -> None:
    """The permission rule (AC6) is for staff roles: external team roles carry none."""
    repo, session = repository(UserType.EXTERNAL, RoleType.EXTERNAL)
    session.scalar = AsyncMock(side_effect=[UserType.EXTERNAL, RoleType.EXTERNAL, None, None])
    await repo.assign(USER, GROUP, TENANT, None)  # no RoleHasNoPermissionsError
    session.commit.assert_awaited_once()


async def test_staff_get_an_internal_role_with_the_default_types() -> None:
    repo, _ = repository(UserType.INTERNAL, RoleType.INTERNAL)
    row = await repo.assign(USER, GROUP, TENANT, None)
    assert row.user_type is None and row.role_type is None  # the database default: internal


async def test_a_contact_cannot_hold_a_staff_role() -> None:
    repo, session = repository(UserType.EXTERNAL, RoleType.INTERNAL)
    with pytest.raises(ApiError) as refused:
        await repo.assign(USER, GROUP, TENANT, None)
    assert (refused.value.status_code, refused.value.code) == (422, "not_staff")
    session.add.assert_not_called()


async def test_staff_cannot_hold_a_customer_contact_role() -> None:
    repo, session = repository(UserType.INTERNAL, RoleType.EXTERNAL)
    with pytest.raises(ApiError) as refused:
        await repo.assign(USER, GROUP, TENANT, None)
    assert (refused.value.status_code, refused.value.code) == (422, "role_not_for_staff")
    session.add.assert_not_called()


@pytest.mark.parametrize(
    ("user_type", "role_type"), [(None, RoleType.INTERNAL), ("internal", None)]
)
async def test_an_unknown_user_or_role_is_left_to_the_database(
    user_type: str | None, role_type: str | None
) -> None:
    repo, session = repository(user_type, role_type)
    await repo.assign(USER, GROUP, TENANT, None)  # the foreign keys report it, as before
    session.add.assert_called_once()
