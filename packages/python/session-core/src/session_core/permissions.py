"""What a user may do, and which tenants they belong to.

* **Internal users:** their permissions are the ``onboard.user_permission`` rows. A sign-in and
  every
  role refresh *rewrite* those rows from the user's Okta groups through the matrix
  (``auth_group`` -> ``auth_group_permission`` -> ``auth_permission``), so the table always
  holds the
  effective set and a removed group takes effect at the next refresh.
* **External users:** they have no ``user_permission`` rows (the table is internal-only). Their role
  is ``primary`` or ``secondary`` (``user_addon_info.is_primary``) and the matrix groups of those
  names carry the permissions. The role is read on every call, so a change applies at once.

Group names are matched exactly (case sensitive). Inactive groups and permissions grant nothing.

The Db* classes work on one ``AsyncSession`` and never commit: the caller owns the transaction, so
a sign-in's permission rewrite and its new session row commit together.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from mckesson_db.constants import TenantStatus, UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    Tenant,
    User,
    UserAddonInfo,
    UserPermission,
    UserTenant,
)
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

PRIMARY = "primary"
SECONDARY = "secondary"


class PermissionStore(Protocol):
    async def codes_for_user(self, user_uid: uuid.UUID, user_type: str) -> set[str]: ...

    async def replace_for_user(self, user_uid: uuid.UUID, groups: frozenset[str]) -> set[str]:
        """Internal users only: rewrite the user's permissions from ``groups``; return the codes."""
        ...


class TenantDirectory(Protocol):
    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]: ...


class DbPermissionStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def codes_for_user(self, user_uid: uuid.UUID, user_type: str) -> set[str]:
        if user_type == UserType.INTERNAL:
            rows = await self._session.scalars(
                select(AuthPermission.code)
                .join(UserPermission, UserPermission.permission_uid == AuthPermission.uid)
                .where(UserPermission.user_uid == user_uid, AuthPermission.is_active)
            )
            return set(rows)
        is_primary = await self._session.scalar(
            select(UserAddonInfo.is_primary).where(UserAddonInfo.user_uid == user_uid)
        )
        if is_primary is None:
            return set()
        return await self._matrix({PRIMARY if is_primary else SECONDARY})

    async def replace_for_user(self, user_uid: uuid.UUID, groups: frozenset[str]) -> set[str]:
        # Two sign-ins of one user at once would both delete and insert, and collide on the unique
        # pair. Lock the user row so they take turns (the lock lasts until the caller commits).
        await self._session.execute(select(User.uid).where(User.uid == user_uid).with_for_update())
        permissions = (
            list(
                await self._session.execute(
                    select(AuthPermission.uid, AuthPermission.code)
                    .join(
                        AuthGroupPermission,
                        AuthGroupPermission.permission_uid == AuthPermission.uid,
                    )
                    .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
                    .where(
                        AuthGroup.is_active,
                        AuthPermission.is_active,
                        AuthGroup.group_name.in_(sorted(groups)),
                    )
                    .distinct()
                )
            )
            if groups
            else []
        )
        await self._session.execute(
            delete(UserPermission).where(UserPermission.user_uid == user_uid)
        )
        self._session.add_all(
            UserPermission(user_uid=user_uid, permission_uid=uid) for uid, _ in permissions
        )
        await self._session.flush()
        return {code for _, code in permissions}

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
