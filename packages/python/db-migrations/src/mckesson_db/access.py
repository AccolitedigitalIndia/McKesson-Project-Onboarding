"""What a staff member may do, read from the portal's own tables.

Roles (``auth_group``) and the permissions they carry (``auth_permission`` through
``auth_group_permission``) are created in the admin screen, and an admin assigns a role to a staff
member in a tenant (``user_group``). Nothing here comes from the sign-in token. Inactive roles and
inactive permissions count for nothing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mckesson_db.constants import INTERNAL_TENANT_UID, UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    UserAddonInfo,
    UserGroup,
)

PRIMARY = "primary"
SECONDARY = "secondary"


@dataclass(frozen=True)
class StaffAccess:
    """A staff member's active role names and active permission codes in one tenant (sorted)."""

    groups: tuple[str, ...]
    permissions: tuple[str, ...]


async def load_staff_access(
    session: AsyncSession, user_uid: uuid.UUID, tenant_uid: uuid.UUID
) -> StaffAccess:
    """The staff member's access in a tenant. Empty when nothing has been assigned to them."""
    groups = await session.scalars(
        select(AuthGroup.group_name)
        .join(UserGroup, UserGroup.group_uid == AuthGroup.uid)
        .where(
            UserGroup.user_uid == user_uid,
            UserGroup.tenant_uid == tenant_uid,
            AuthGroup.is_active,
        )
        .order_by(AuthGroup.group_name)
    )
    permissions = await session.scalars(
        select(AuthPermission.code)
        .join(AuthGroupPermission, AuthGroupPermission.permission_uid == AuthPermission.uid)
        .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
        .join(UserGroup, UserGroup.group_uid == AuthGroup.uid)
        .where(
            UserGroup.user_uid == user_uid,
            UserGroup.tenant_uid == tenant_uid,
            AuthGroup.is_active,
            AuthPermission.is_active,
        )
        .distinct()
        .order_by(AuthPermission.code)
    )
    return StaffAccess(groups=tuple(groups), permissions=tuple(permissions))


async def _matrix_codes(session: AsyncSession, group_names: set[str]) -> frozenset[str]:
    rows = await session.scalars(
        select(AuthPermission.code)
        .join(AuthGroupPermission, AuthGroupPermission.permission_uid == AuthPermission.uid)
        .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
        .where(
            AuthGroup.is_active,
            AuthPermission.is_active,
            AuthGroup.group_name.in_(sorted(group_names)),
        )
        .distinct()
    )
    return frozenset(rows)


async def load_permission_codes(
    session: AsyncSession, user_uid: uuid.UUID, user_type: str
) -> frozenset[str]:
    """The active permission codes a user holds right now.

    Internal users: their active roles in the internal tenant. External users: the ``primary`` or
    ``secondary`` matrix group, from ``user_addon_info.is_primary``. Empty when nothing applies.
    """
    if user_type == UserType.INTERNAL:
        access = await load_staff_access(session, user_uid, INTERNAL_TENANT_UID)
        return frozenset(access.permissions)
    is_primary = await session.scalar(
        select(UserAddonInfo.is_primary).where(UserAddonInfo.user_uid == user_uid)
    )
    if is_primary is None:
        return frozenset()
    return await _matrix_codes(session, {PRIMARY if is_primary else SECONDARY})
