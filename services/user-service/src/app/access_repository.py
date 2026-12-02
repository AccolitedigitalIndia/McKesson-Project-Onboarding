"""All database access for roles, permissions and role assignments. Routes never touch SQLAlchemy.

Writes commit before they return (see ``app.db.get_session``). Rules the database enforces
(unique names, foreign keys, staff-only assignments) surface as ``IntegrityError`` and are mapped by
the routes with ``app.errors.map_integrity_error``.
"""

from __future__ import annotations

import logging
import uuid
from typing import TypeVar

from mckesson_db.access import load_staff_access
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    User,
    UserGroup,
)
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("user_service")

RowT = TypeVar("RowT", AuthGroup, AuthPermission)


def _like(term: str) -> str:
    escaped = term.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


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
        log.info("permission_created permission_uid=%s", row.uid)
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
        return await self._apply(row, changes, actor, "permission_updated", "permission_uid")

    async def delete_permission(self, uid: uuid.UUID) -> bool:
        """``False`` if it does not exist. A permission mapped to a role raises IntegrityError."""
        deleted = (
            await self._session.scalar(
                delete(AuthPermission)
                .where(AuthPermission.uid == uid)
                .returning(AuthPermission.uid)
            )
        ) is not None
        await self._session.commit()
        if deleted:
            log.info("permission_deleted permission_uid=%s", uid)
        return deleted

    # --- groups (roles) ----------------------------------------------------------------------

    async def create_group(
        self, group_name: str, description: str | None, is_active: bool, actor: uuid.UUID | None
    ) -> AuthGroup:
        row = AuthGroup(
            group_name=group_name,
            description=description,
            is_active=is_active,
            created_by=actor,
            updated_by=actor,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        log.info("group_created group_uid=%s", row.uid)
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
        return await self._apply(row, changes, actor, "group_updated", "group_uid")

    async def delete_group(self, uid: uuid.UUID) -> bool:
        """``False`` if it does not exist. Its permission mappings go with it (database cascade);
        a role that is still assigned to someone raises IntegrityError."""
        deleted = (
            await self._session.scalar(
                delete(AuthGroup).where(AuthGroup.uid == uid).returning(AuthGroup.uid)
            )
        ) is not None
        await self._session.commit()
        if deleted:
            log.info("group_deleted group_uid=%s", uid)
        return deleted

    # --- group <-> permission ----------------------------------------------------------------

    async def list_group_permissions(
        self, group_uid: uuid.UUID
    ) -> list[AuthGroupPermission] | None:
        """The role's mappings, or ``None`` if the role does not exist."""
        if await self.get_group(group_uid) is None:
            return None
        rows = await self._session.scalars(
            select(AuthGroupPermission)
            .where(AuthGroupPermission.group_uid == group_uid)
            .order_by(AuthGroupPermission.created_at, AuthGroupPermission.uid)
        )
        return list(rows)

    async def add_group_permission(
        self, group_uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> AuthGroupPermission | None:
        """``None`` if the role does not exist; an unknown permission or a repeat is rejected by
        the database."""
        if await self.get_group(group_uid) is None:
            return None
        row = AuthGroupPermission(
            group_uid=group_uid, permission_uid=permission_uid, created_by=actor, updated_by=actor
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        log.info("group_permission_added group_uid=%s permission_uid=%s", group_uid, permission_uid)
        return row

    async def remove_group_permission(
        self, group_uid: uuid.UUID, permission_uid: uuid.UUID
    ) -> bool:
        removed = (
            await self._session.scalar(
                delete(AuthGroupPermission)
                .where(
                    AuthGroupPermission.group_uid == group_uid,
                    AuthGroupPermission.permission_uid == permission_uid,
                )
                .returning(AuthGroupPermission.uid)
            )
        ) is not None
        await self._session.commit()
        if removed:
            log.info(
                "group_permission_removed group_uid=%s permission_uid=%s", group_uid, permission_uid
            )
        return removed

    async def set_group_permissions(
        self, group_uid: uuid.UUID, permission_uids: list[uuid.UUID], actor: uuid.UUID | None
    ) -> list[AuthGroupPermission] | None:
        """Make the role carry exactly ``permission_uids`` (what the admin screen saves).

        ``None`` if the role does not exist. Mappings already there are kept, so their
        ``created_at`` / ``created_by`` stay; only the difference is written, in one transaction.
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
        stale = set(existing) - wanted
        if stale:
            await self._session.execute(
                delete(AuthGroupPermission).where(
                    AuthGroupPermission.group_uid == group_uid,
                    AuthGroupPermission.permission_uid.in_(stale),
                )
            )
        added = wanted - set(existing)
        self._session.add_all(
            AuthGroupPermission(
                group_uid=group_uid, permission_uid=p, created_by=actor, updated_by=actor
            )
            for p in sorted(added)
        )
        await self._session.flush()
        await self._session.commit()
        log.info(
            "group_permissions_set group_uid=%s added=%d removed=%d",
            group_uid,
            len(added),
            len(stale),
        )
        return await self.list_group_permissions(group_uid)

    # --- user_group (role assignments) -------------------------------------------------------

    async def assign(
        self,
        user_uid: uuid.UUID,
        group_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        actor: uuid.UUID | None,
    ) -> UserGroup:
        """Give a staff member a role in a tenant. The database rejects an external user, a tenant
        the user does not belong to, an unknown role and a repeat."""
        row = UserGroup(
            user_uid=user_uid,
            group_uid=group_uid,
            tenant_uid=tenant_uid,
            created_by=actor,
            updated_by=actor,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.commit()
        log.info(
            "role_assigned user_uid=%s group_uid=%s tenant_uid=%s actor_uid=%s",
            user_uid,
            group_uid,
            tenant_uid,
            actor,
        )
        return row

    async def get_assignment(self, uid: uuid.UUID) -> UserGroup | None:
        return await self._session.scalar(
            select(UserGroup).where(UserGroup.uid == uid).execution_options(populate_existing=True)
        )

    async def list_assignments(
        self,
        *,
        user_uid: uuid.UUID | None,
        group_uid: uuid.UUID | None,
        tenant_uid: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[UserGroup], int]:
        conditions: list[ColumnElement[bool]] = []
        if user_uid is not None:
            conditions.append(UserGroup.user_uid == user_uid)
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

    async def revoke(self, uid: uuid.UUID, actor: uuid.UUID | None) -> bool:
        row = await self.get_assignment(uid)
        if row is None:
            return False
        await self._session.delete(row)
        await self._session.commit()
        log.info(
            "role_revoked user_uid=%s group_uid=%s tenant_uid=%s actor_uid=%s",
            row.user_uid,
            row.group_uid,
            row.tenant_uid,
            actor,
        )
        return True

    # --- effective access --------------------------------------------------------------------

    async def access(
        self, user_uid: uuid.UUID, tenant_uid: uuid.UUID
    ) -> tuple[list[str], list[str]] | None:
        """(active role names, active permission codes) of a staff member in a tenant, or ``None``
        if the user does not exist. Inactive roles and permissions count for nothing."""
        if await self._session.scalar(select(User.uid).where(User.uid == user_uid)) is None:
            return None
        access = await load_staff_access(self._session, user_uid, tenant_uid)
        return list(access.groups), list(access.permissions)

    # --- shared ------------------------------------------------------------------------------

    async def _apply(
        self,
        row: RowT,
        changes: dict[str, object],
        actor: uuid.UUID | None,
        event: str,
        id_field: str,
    ) -> RowT:
        for field, value in changes.items():
            setattr(row, field, value)
        if actor is not None:  # an anonymous edit never erases who made the previous one
            row.updated_by = actor
        await self._session.flush()
        await self._session.commit()
        log.info("%s %s=%s fields=%s", event, id_field, row.uid, ",".join(sorted(changes)))
        await self._session.refresh(row)
        return row
