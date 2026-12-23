"""What a staff member may do, read from the portal's own tables.

Roles (``auth_group``) and the permissions they carry (``auth_permission`` through
``auth_group_permission``) are created in the admin screen, and an admin assigns a role to a staff
member in a tenant (``user_group``). Nothing here comes from the sign-in token. Inactive roles and
inactive permissions count for nothing.

A staff member can belong to several internal tenants (Provider Solutions, SES, ...). What they may
do is the union of their roles in those tenants. Which tenants' data they may SEE is
``tenant_scope``: a member of the super tenant sees every tenant, anyone else only their own, and
no tenants means nothing (never "no filter").
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mckesson_db.constants import SUPER_TENANT_UID, TenantStatus, TenantType, UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    Tenant,
    UserAddonInfo,
    UserGroup,
    UserTenant,
)

PRIMARY = "primary"
SECONDARY = "secondary"


@dataclass(frozen=True)
class StaffAccess:
    """A staff member's active role names and active permission codes in one tenant (sorted)."""

    groups: tuple[str, ...]
    permissions: tuple[str, ...]


def _as_set(tenant_uids: uuid.UUID | Iterable[uuid.UUID]) -> frozenset[uuid.UUID]:
    return frozenset([tenant_uids] if isinstance(tenant_uids, uuid.UUID) else tenant_uids)


async def load_staff_access(
    session: AsyncSession, user_uid: uuid.UUID, tenant_uids: uuid.UUID | Iterable[uuid.UUID]
) -> StaffAccess:
    """The staff member's access in one tenant, or the union over several. Empty when nothing has
    been assigned to them (and for an empty set of tenants)."""
    tenants = _as_set(tenant_uids)
    if not tenants:
        return StaffAccess(groups=(), permissions=())
    groups = await session.scalars(
        select(AuthGroup.group_name)
        .join(UserGroup, UserGroup.group_uid == AuthGroup.uid)
        .where(
            UserGroup.user_uid == user_uid,
            UserGroup.tenant_uid.in_(tenants),
            UserGroup.is_active,
            AuthGroup.is_active,
        )
        .distinct()
        .order_by(AuthGroup.group_name)
    )
    permissions = await session.scalars(
        select(AuthPermission.code)
        .join(AuthGroupPermission, AuthGroupPermission.permission_uid == AuthPermission.uid)
        .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
        .join(UserGroup, UserGroup.group_uid == AuthGroup.uid)
        .where(
            UserGroup.user_uid == user_uid,
            UserGroup.tenant_uid.in_(tenants),
            UserGroup.is_active,
            AuthGroupPermission.is_active,
            AuthGroup.is_active,
            AuthPermission.is_active,
        )
        .distinct()
        .order_by(AuthPermission.code)
    )
    return StaffAccess(groups=tuple(groups), permissions=tuple(permissions))


@dataclass(frozen=True)
class TenantInfo:
    """A tenant a user belongs to: what a screen needs to show it (never a secret)."""

    uid: uuid.UUID
    code: str
    name: str


async def load_staff_tenants(session: AsyncSession, user_uid: uuid.UUID) -> tuple[TenantInfo, ...]:
    """The active internal tenants the user belongs to right now, by code. A disabled tenant, and
    a membership an admin has removed, count for nothing."""
    rows = await session.execute(
        select(Tenant.uid, Tenant.tenant_code, Tenant.name)
        .join(UserTenant, UserTenant.tenant_uid == Tenant.uid)
        .where(
            UserTenant.user_uid == user_uid,
            Tenant.tenant_type == TenantType.INTERNAL,
            Tenant.status == TenantStatus.ACTIVE,
        )
        .order_by(Tenant.tenant_code)
    )
    return tuple(TenantInfo(uid=r[0], code=r[1], name=r[2]) for r in rows)


@dataclass(frozen=True)
class TenantScope:
    """Which tenants' data a caller may see: everything, or only these tenants.

    ``everything`` is true only for a member of the super tenant. An empty ``tenant_uids`` with
    ``everything`` false means NOTHING is visible: it must never be read as "no filter".
    """

    everything: bool
    tenant_uids: frozenset[uuid.UUID]

    def allows(self, tenant_uid: uuid.UUID) -> bool:
        return self.everything or tenant_uid in self.tenant_uids


def tenant_scope(tenant_uids: Iterable[uuid.UUID]) -> TenantScope:
    """The scope of a caller from the tenants they belong to right now (the token's tenant list,
    narrowed to current memberships). Being in the super tenant is visibility only: what the caller
    may do still comes from their roles."""
    tenants = frozenset(tenant_uids)
    return TenantScope(everything=SUPER_TENANT_UID in tenants, tenant_uids=tenants)


def owner_pool_tenants(
    case_tenant: uuid.UUID, assigner: TenantScope | None
) -> frozenset[uuid.UUID]:
    """The tenants whose Onboarding Specialists a Team Lead may pick as the owner of a case.

    The rule, one copy for every service:

    * a Team Lead of Provider Solutions or of SES: the specialists of the tenant that owns the case
      (the case is in their own tenant, so these are their own tenant's);
    * a Team Lead of McKesson (the super tenant): the specialists of the tenant that owns the case
      and the specialists of the McKesson tenant.

    ``assigner`` is the Team Lead's tenant scope; ``None`` (no assigner, as in a read of who could
    be assigned) is the narrow rule. The role is checked by the caller: this says only WHERE it
    may be held."""
    if assigner is not None and assigner.everything:
        return frozenset({case_tenant, SUPER_TENANT_UID})
    return frozenset({case_tenant})


def owner_qualifying_tenants(case_tenant: uuid.UUID) -> frozenset[uuid.UUID]:
    """Where a person may belong to keep owning a case of ``case_tenant`` once they have it: the
    case's own tenant or the McKesson tenant. Wider than ``owner_pool_tenants`` on purpose: the
    check that gives a case back to the Team Lead when its owner loses access does not know who
    assigned it, so it must accept everyone any Team Lead may have picked."""
    return frozenset({case_tenant, SUPER_TENANT_UID})


async def _matrix_codes(session: AsyncSession, group_names: set[str]) -> frozenset[str]:
    rows = await session.scalars(
        select(AuthPermission.code)
        .join(AuthGroupPermission, AuthGroupPermission.permission_uid == AuthPermission.uid)
        .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
        .where(
            AuthGroupPermission.is_active,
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

    Internal users: their active roles in every internal tenant they belong to. External users:
    the ``primary`` or ``secondary`` matrix group, from ``user_addon_info.is_primary``. Empty when
    nothing applies.
    """
    if user_type == UserType.INTERNAL:
        tenants = await load_staff_tenants(session, user_uid)
        access = await load_staff_access(session, user_uid, [t.uid for t in tenants])
        return frozenset(access.permissions)
    is_primary = await session.scalar(
        select(UserAddonInfo.is_primary).where(UserAddonInfo.user_uid == user_uid)
    )
    if is_primary is None:
        return frozenset()
    return await _matrix_codes(session, {PRIMARY if is_primary else SECONDARY})
