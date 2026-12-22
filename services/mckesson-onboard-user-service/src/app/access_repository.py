"""All database access for roles, permissions and role assignments. Routes never touch SQLAlchemy.

Writes commit before they return (see ``app.db.get_session``). Rules the database enforces
(unique names, foreign keys, staff-only assignments) surface as ``IntegrityError`` and are mapped by
the routes with ``app.errors.map_integrity_error``.
"""

from __future__ import annotations

import uuid
from typing import NamedTuple, TypeVar

from mckesson_db.access import load_staff_access, load_staff_tenants
from mckesson_db.constants import RoleType, UserStatus, UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    User,
    UserGroup,
    UserTenant,
)
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError, RoleHasNoPermissionsError

RowT = TypeVar("RowT", AuthGroup, AuthPermission)


class RevokedAssignment(NamedTuple):
    """The ids of the role assignment a revoke deactivated (kept for the caller to log)."""

    user_uid: uuid.UUID
    group_uid: uuid.UUID
    tenant_uid: uuid.UUID


class PermissionSetResult(NamedTuple):
    rows: list[AuthGroupPermission]
    added: int
    removed: int


def _like(term: str) -> str:
    escaped = term.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


def _by(actor: uuid.UUID | None) -> dict[str, uuid.UUID]:
    """``updated_by`` for a bulk update; an anonymous change never erases who made the last one."""
    return {} if actor is None else {"updated_by": actor}


class AccessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # --- permissions -------------------------------------------------------------------------

    async def create_permission(
        self, code: str, description: str | None, is_active: bool, actor: uuid.UUID | None
    ) -> AuthPermission:
        row = AuthPermission(
            code=code,
            description=description,
            is_active=is_active,
            created_by=actor,
            updated_by=actor,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        return row

    async def get_permission(self, uid: uuid.UUID) -> AuthPermission | None:
        return await self._session.scalar(
            select(AuthPermission)
            .where(AuthPermission.uid == uid)
            .execution_options(populate_existing=True)
        )

    async def list_permissions(
        self, *, q: str | None, is_active: bool | None, limit: int, offset: int
    ) -> tuple[list[AuthPermission], int]:
        conditions: list[ColumnElement[bool]] = []
        if q:
            conditions.append(AuthPermission.code.ilike(_like(q), escape="\\"))
        if is_active is not None:
            conditions.append(AuthPermission.is_active == is_active)
        total = await self._session.scalar(
            select(func.count()).select_from(AuthPermission).where(*conditions)
        )
        rows = await self._session.scalars(
            select(AuthPermission)
            .where(*conditions)
            .order_by(AuthPermission.code)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total or 0

    async def update_permission(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> AuthPermission | None:
        row = await self.get_permission(uid)
        if row is None:
            return None
        return await self._apply(row, changes, actor)

    async def deactivate_permission(self, uid: uuid.UUID, actor: uuid.UUID | None = None) -> bool:
        """Take the permission out of use; the row stays (``deactivated_at`` says since when).
        ``False`` if it does not exist or is already inactive."""
        done = (
            await self._session.scalar(
                update(AuthPermission)
                .where(AuthPermission.uid == uid, AuthPermission.is_active)
                .values(is_active=False, **_by(actor))
                .returning(AuthPermission.uid)
            )
        ) is not None
        await self._session.commit()
        return done

    # --- groups (roles) ----------------------------------------------------------------------

    async def create_group(
        self,
        group_name: str,
        role_type: RoleType,
        description: str | None,
        is_active: bool,
        actor: uuid.UUID | None,
    ) -> AuthGroup:
        row = AuthGroup(
            group_name=group_name,
            role_type=role_type,
            description=description,
            is_active=is_active,
            created_by=actor,
            updated_by=actor,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        return row

    async def get_group(self, uid: uuid.UUID) -> AuthGroup | None:
        return await self._session.scalar(
            select(AuthGroup).where(AuthGroup.uid == uid).execution_options(populate_existing=True)
        )

    async def list_groups(
        self, *, q: str | None, is_active: bool | None, limit: int, offset: int
    ) -> tuple[list[AuthGroup], int]:
        conditions: list[ColumnElement[bool]] = []
        if q:
            conditions.append(AuthGroup.group_name.ilike(_like(q), escape="\\"))
        if is_active is not None:
            conditions.append(AuthGroup.is_active == is_active)
        total = await self._session.scalar(
            select(func.count()).select_from(AuthGroup).where(*conditions)
        )
        rows = await self._session.scalars(
            select(AuthGroup)
            .where(*conditions)
            .order_by(AuthGroup.group_name)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total or 0

    async def update_group(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> AuthGroup | None:
        row = await self.get_group(uid)
        if row is None:
            return None
        return await self._apply(row, changes, actor)

    async def deactivate_group(self, uid: uuid.UUID, actor: uuid.UUID | None = None) -> bool:
        """Take the role out of use; the row, its mappings and its assignments stay, and an
        inactive role grants nothing. ``False`` if it does not exist or is already inactive."""
        done = (
            await self._session.scalar(
                update(AuthGroup)
                .where(AuthGroup.uid == uid, AuthGroup.is_active)
                .values(is_active=False, **_by(actor))
                .returning(AuthGroup.uid)
            )
        ) is not None
        await self._session.commit()
        return done

    # --- group <-> permission ----------------------------------------------------------------

    async def list_group_permissions(
        self, group_uid: uuid.UUID
    ) -> list[AuthGroupPermission] | None:
        """The role's mappings, or ``None`` if the role does not exist."""
        if await self.get_group(group_uid) is None:
            return None
        rows = await self._session.scalars(
            select(AuthGroupPermission)
            .where(AuthGroupPermission.group_uid == group_uid, AuthGroupPermission.is_active)
            .order_by(AuthGroupPermission.created_at, AuthGroupPermission.uid)
        )
        return list(rows)

    async def add_group_permission(
        self, group_uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> AuthGroupPermission | None:
        """``None`` if the role does not exist; an unknown permission or an active repeat is
        rejected by the database. A mapping that was taken off earlier is switched back on."""
        if await self.get_group(group_uid) is None:
            return None
        earlier = await self._session.scalar(
            select(AuthGroupPermission)
            .where(
                AuthGroupPermission.group_uid == group_uid,
                AuthGroupPermission.permission_uid == permission_uid,
                AuthGroupPermission.is_active.is_(False),
            )
            .with_for_update()
        )
        if earlier is not None:
            earlier.is_active = True
            earlier.updated_by = actor if actor is not None else earlier.updated_by
            await self._session.flush()
            await self._session.commit()
            await self._session.refresh(earlier)
            return earlier
        row = AuthGroupPermission(
            group_uid=group_uid, permission_uid=permission_uid, created_by=actor, updated_by=actor
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        return row

    async def remove_group_permission(
        self, group_uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None = None
    ) -> bool:
        """Deactivate the mapping (the row stays). ``False`` if there is no active one."""
        removed = (
            await self._session.scalar(
                update(AuthGroupPermission)
                .where(
                    AuthGroupPermission.group_uid == group_uid,
                    AuthGroupPermission.permission_uid == permission_uid,
                    AuthGroupPermission.is_active,
                )
                .values(is_active=False, **_by(actor))
                .returning(AuthGroupPermission.uid)
            )
        ) is not None
        await self._session.commit()
        return removed

    async def set_group_permissions(
        self, group_uid: uuid.UUID, permission_uids: list[uuid.UUID], actor: uuid.UUID | None
    ) -> PermissionSetResult | None:
        """Make the role carry exactly ``permission_uids`` (what the admin screen saves).

        ``None`` if the role does not exist. Otherwise the resulting mappings with how many were
        added and removed (for the caller to log). Mappings already active are kept, so their
        ``created_at`` / ``created_by`` stay; only the difference is written, in one transaction:
        mappings no longer wanted are deactivated, ones wanted again are switched back on.
        """
        locked = await self._session.scalar(
            select(AuthGroup.uid).where(AuthGroup.uid == group_uid).with_for_update()
        )
        if locked is None:
            return None
        wanted = set(permission_uids)
        existing = {
            row.permission_uid: row
            for row in await self._session.scalars(
                select(AuthGroupPermission).where(AuthGroupPermission.group_uid == group_uid)
            )
        }
        active = {p for p, row in existing.items() if row.is_active}
        stale = active - wanted
        if stale:
            await self._session.execute(
                update(AuthGroupPermission)
                .where(
                    AuthGroupPermission.group_uid == group_uid,
                    AuthGroupPermission.permission_uid.in_(stale),
                )
                .values(is_active=False, **_by(actor))
            )
        added = wanted - active
        revived = {p for p in added if p in existing}
        for p in revived:
            existing[p].is_active = True
            if actor is not None:
                existing[p].updated_by = actor
        self._session.add_all(
            AuthGroupPermission(
                group_uid=group_uid, permission_uid=p, created_by=actor, updated_by=actor
            )
            for p in sorted(added - revived)
        )
        await self._session.flush()
        await self._session.commit()
        rows = await self.list_group_permissions(group_uid)
        if rows is None:  # the role was deleted by someone else right after our commit
            return None
        return PermissionSetResult(rows, added=len(added), removed=len(stale))

    # --- user_group (role assignments) -------------------------------------------------------

    async def assign(
        self,
        user_uid: uuid.UUID,
        group_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        actor: uuid.UUID | None,
    ) -> UserGroup:
        """Give a role to a person in a tenant: a staff member an internal role, a customer contact
        an external role (the external teams of workflow v2.2).

        ``user_group.user_type`` and ``role_type`` are the other half of the composite foreign keys
        and must say what the user and the role really are, so both are read here and written
        together: external + external is allowed, internal + internal is the usual case. A
        mismatch (a contact with an internal role, staff with a customer-contact role) is a 422. An
        unknown user or role keeps the defaults, so the database reports it as before
        (``not_staff`` / ``role_not_found``). The database still rejects a tenant the user does not
        belong to and an active repeat. An assignment that was revoked earlier is switched back on.

        A staff role that carries no active permission is refused too
        (``RoleHasNoPermissionsError``), after those checks and before the commit, switching back
        on included: the person would hold a role that grants nothing, and could not sign in. A
        customer-contact (external) role is exempt: contacts do not sign in to the staff app, and
        their team roles carry no permission."""
        user_type = await self._session.scalar(select(User.user_type).where(User.uid == user_uid))
        # The role row is locked FIRST, before anything else is touched. Every transaction that
        # changes a role and then its mappings takes the role's lock first too, so a wait is always
        # for a transaction that holds only the role: never a cycle (a lock-order deadlock between
        # this assignment and such an edit). Keep this the first lock this method takes.
        role_type = await self._session.scalar(
            select(AuthGroup.role_type).where(AuthGroup.uid == group_uid).with_for_update(read=True)
        )
        if user_type is not None and role_type is not None and user_type != role_type:
            if user_type == UserType.EXTERNAL:
                raise ApiError(
                    422, "not_staff", "A customer contact holds only a customer-contact role"
                )
            raise ApiError(
                422,
                "role_not_for_staff",
                "That role is for customer contacts and cannot be given to staff",
            )
        staff_role = role_type == RoleType.INTERNAL  # an unknown role is left to the database
        earlier = await self._session.scalar(
            select(UserGroup)
            .where(
                UserGroup.user_uid == user_uid,
                UserGroup.group_uid == group_uid,
                UserGroup.tenant_uid == tenant_uid,
                UserGroup.is_active.is_(False),
            )
            .with_for_update()
        )
        if earlier is not None:
            earlier.is_active = True
            if actor is not None:
                earlier.updated_by = actor
            await self._session.flush()
            if staff_role and not await self.group_holds_active_permission(group_uid):
                await self._session.rollback()
                raise RoleHasNoPermissionsError
            await self._session.commit()
            await self._session.refresh(earlier)
            return earlier
        row = UserGroup(
            user_uid=user_uid,
            group_uid=group_uid,
            tenant_uid=tenant_uid,
            created_by=actor,
            updated_by=actor,
        )
        if user_type == UserType.EXTERNAL and role_type == RoleType.EXTERNAL:
            row.user_type = UserType.EXTERNAL
            row.role_type = RoleType.EXTERNAL
        self._session.add(row)
        await self._session.flush()
        if staff_role and not await self.group_holds_active_permission(group_uid):
            await self._session.rollback()
            raise RoleHasNoPermissionsError
        await self._session.commit()
        return row

    async def group_holds_active_permission(self, group_uid: uuid.UUID) -> bool:
        """True if the role is active and mapped to at least one active permission. A deactivated
        role, an inactive permission, or a mapping that was removed (deactivated, not deleted)
        grants nothing, so it does not count: sign-in reads permissions only through active roles,
        mappings and permissions (``mckesson_db.access``), and this must agree with it.

        The row found is locked ``FOR SHARE`` (the role, the mapping and its permission) until the
        caller's transaction ends. A plain read would see the last committed state, so an edit
        committing between this check and the caller's commit (the last mapping removed, the
        permission or the role deactivated) would leave a role that grants nothing assigned. With
        the lock, an edit that is already under way makes this wait for it and see the result, and
        one that comes later waits for the assignment to commit. Call it inside the transaction
        that saves the assignment, as ``assign`` does."""
        found = await self._session.scalar(
            select(AuthGroupPermission.group_uid)
            .join(AuthPermission, AuthPermission.uid == AuthGroupPermission.permission_uid)
            .join(AuthGroup, AuthGroup.uid == AuthGroupPermission.group_uid)
            .where(
                AuthGroupPermission.group_uid == group_uid,
                AuthGroupPermission.is_active.is_(True),
                AuthPermission.is_active.is_(True),
                AuthGroup.is_active.is_(True),
            )
            .limit(1)
            .with_for_update(read=True, of=(AuthGroupPermission, AuthPermission, AuthGroup))
        )
        return found is not None

    async def get_assignment(self, uid: uuid.UUID) -> UserGroup | None:
        return await self._session.scalar(
            select(UserGroup).where(UserGroup.uid == uid).execution_options(populate_existing=True)
        )

    async def list_assignments(
        self,
        *,
        user_uids: list[uuid.UUID] | None,
        group_uid: uuid.UUID | None,
        tenant_uid: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[UserGroup], int]:
        conditions: list[ColumnElement[bool]] = [UserGroup.is_active.is_(True)]
        if user_uids is not None:
            conditions.append(UserGroup.user_uid.in_(user_uids))
        if group_uid is not None:
            conditions.append(UserGroup.group_uid == group_uid)
        if tenant_uid is not None:
            conditions.append(UserGroup.tenant_uid == tenant_uid)
        total = await self._session.scalar(
            select(func.count()).select_from(UserGroup).where(*conditions)
        )
        rows = await self._session.scalars(
            select(UserGroup)
            .where(*conditions)
            .order_by(UserGroup.created_at, UserGroup.uid)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total or 0

    async def revoke(
        self, uid: uuid.UUID, actor: uuid.UUID | None = None
    ) -> RevokedAssignment | None:
        """Deactivate the assignment and return its ids, or ``None`` if there is no active one.

        One statement: of two simultaneous revokes exactly one switches the row off and gets the
        ids, the other matches nothing and gets ``None`` (no read-then-update to go stale).
        """
        row = (
            await self._session.execute(
                update(UserGroup)
                .where(UserGroup.uid == uid, UserGroup.is_active)
                .values(is_active=False, **_by(actor))
                .returning(UserGroup.user_uid, UserGroup.group_uid, UserGroup.tenant_uid)
            )
        ).one_or_none()
        await self._session.commit()
        return None if row is None else RevokedAssignment(*row)

    # --- who holds a role, who is staff of a tenant -------------------------------------------

    async def role_types(self, role: str) -> set[RoleType]:
        """The types of the active roles with this name (empty: no such role)."""
        rows = await self._session.scalars(
            select(AuthGroup.role_type).where(AuthGroup.group_name == role, AuthGroup.is_active)
        )
        return {RoleType(r) for r in rows}

    async def role_members(
        self, role: str, tenant_uids: list[uuid.UUID] | None
    ) -> list[tuple[uuid.UUID, str]]:
        """The ACTIVE users of the role's own type (an internal role: staff; an external role: a
        customer contact) who hold the active role in at least one tenant, by name. With
        ``tenant_uids`` only those who hold the role IN one of these tenants (an empty list:
        nobody): a role held in another tenant does not count, and the database pins the holder
        to be a member of the tenant the role is held in (``user_group_membership_fk``)."""
        if tenant_uids is not None and not tenant_uids:
            return []
        query = (
            select(User.uid, User.display_name)
            .join(UserGroup, UserGroup.user_uid == User.uid)
            .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
            .where(
                AuthGroup.group_name == role,
                AuthGroup.is_active,
                UserGroup.is_active,
                User.user_type == AuthGroup.role_type,
                User.status == UserStatus.ACTIVE,
            )
            .distinct()
            .order_by(User.display_name, User.uid)
        )
        if tenant_uids is not None:
            query = query.where(UserGroup.tenant_uid.in_(tenant_uids))
        return [(r[0], str(r[1])) for r in await self._session.execute(query)]

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        """An active internal user who holds at least one ACTIVE role (in any tenant) and belongs
        to this tenant. A deactivated role counts for nothing. Being in the super tenant is not
        membership of this one."""
        found = await self._session.scalar(
            select(User.uid).where(
                User.uid == user_uid,
                User.user_type == UserType.INTERNAL,
                User.status == UserStatus.ACTIVE,
                select(UserGroup.uid)
                .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
                .where(UserGroup.user_uid == User.uid, UserGroup.is_active, AuthGroup.is_active)
                .exists(),
                select(UserTenant.user_uid)
                .where(UserTenant.user_uid == User.uid, UserTenant.tenant_uid == tenant_uid)
                .exists(),
            )
        )
        return found is not None

    # --- effective access --------------------------------------------------------------------

    async def access(
        self, user_uid: uuid.UUID, tenant_uid: uuid.UUID | None
    ) -> tuple[list[str], list[str]] | None:
        """(active role names, active permission codes) of a staff member in a tenant (or added
        together over every internal tenant they belong to when ``tenant_uid`` is ``None``), or
        ``None`` if the user does not exist. Inactive roles and permissions count for nothing, and
        so does everything of a user who is not an ACTIVE internal user (a disabled or pending
        staff member, or a customer contact): such a user gets empty lists, so a stale session of a
        disabled person cannot keep a permission another service reads here."""
        row = (
            await self._session.execute(
                select(User.user_type, User.status).where(User.uid == user_uid)
            )
        ).first()
        if row is None:
            return None
        if row.user_type != UserType.INTERNAL or row.status != UserStatus.ACTIVE:
            return [], []
        if tenant_uid is None:
            tenants = [t.uid for t in await load_staff_tenants(self._session, user_uid)]
            access = await load_staff_access(self._session, user_uid, tenants)
        else:
            access = await load_staff_access(self._session, user_uid, tenant_uid)
        return list(access.groups), list(access.permissions)

    # --- shared ------------------------------------------------------------------------------

    async def _apply(
        self,
        row: RowT,
        changes: dict[str, object],
        actor: uuid.UUID | None,
    ) -> RowT:
        for field, value in changes.items():
            setattr(row, field, value)
        if actor is not None:  # an anonymous edit never erases who made the previous one
            row.updated_by = actor
        await self._session.flush()
        await self._session.commit()
        await self._session.refresh(row)
        return row
