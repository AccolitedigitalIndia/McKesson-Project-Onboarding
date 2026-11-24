"""What a user may do, and which tenants they belong to.

* **Internal users (staff):** their roles are assigned in the portal's admin screen
  (``onboard.user_group``: a role, ``auth_group``, held in a tenant) and the roles carry the
  permissions (``auth_group_permission`` -> ``auth_permission``). Nothing comes from the sign-in
  token (Okta sends staff no groups), so a sign-in writes nothing and the permissions are read from
  the database on every call: a role removed in the admin screen stops working at once. The
  access is read through ``mckesson_db.access.load_staff_access`` in the internal tenant.
* **External users:** their role is ``primary`` or ``secondary`` (``user_addon_info.is_primary``)
  and the matrix groups of those names carry the permissions. The role is read on every call, so a
  change applies at once.

Inactive roles and permissions grant nothing.

The Db* classes work on one ``AsyncSession`` and never commit: the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from mckesson_db.access import load_staff_access
from mckesson_db.constants import INTERNAL_TENANT_UID, TenantStatus, UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    Tenant,
    UserAddonInfo,
    UserTenant,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

PRIMARY = "primary"
SECONDARY = "secondary"


class PermissionStore(Protocol):
    async def codes_for_user(self, user_uid: uuid.UUID, user_type: str) -> set[str]: ...

    async def replace_for_user(self, user_uid: uuid.UUID, groups: frozenset[str]) -> set[str]:
        """Deprecated, kept so callers keep working: it no longer writes anything.

        Staff permissions are assigned in the portal (``user_group``), not derived from Okta
        groups, so ``groups`` is ignored and the user's current permissions are returned.
        """
        ...


class TenantDirectory(Protocol):
    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]: ...


class DbPermissionStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def codes_for_user(self, user_uid: uuid.UUID, user_type: str) -> set[str]:
        if user_type == UserType.INTERNAL:
            access = await load_staff_access(self._session, user_uid, INTERNAL_TENANT_UID)
            return set(access.permissions)
        is_primary = await self._session.scalar(
            select(UserAddonInfo.is_primary).where(UserAddonInfo.user_uid == user_uid)
        )
        if is_primary is None:
            return set()
        return await self._matrix({PRIMARY if is_primary else SECONDARY})

    async def replace_for_user(self, user_uid: uuid.UUID, groups: frozenset[str]) -> set[str]:
        """Deprecated no-op (see the protocol): returns the staff member's portal permissions."""
        return await self.codes_for_user(user_uid, UserType.INTERNAL)

    async def _matrix(self, group_names: set[str]) -> set[str]:
        rows = await self._session.scalars(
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
        return set(rows)


class DbTenantDirectory:
    """The tenants a user belongs to: ``onboard.user_tenant``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        rows = await self._session.scalars(
            select(UserTenant.tenant_uid)
            .join(Tenant, Tenant.uid == UserTenant.tenant_uid)
            .where(UserTenant.user_uid == user_uid, Tenant.status == TenantStatus.ACTIVE)
        )
        return frozenset(rows)
