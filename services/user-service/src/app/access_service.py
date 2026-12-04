"""Business logic between the access routes and ``AccessRepository``.

Routes call this class, never the repository. Logging lives here, not in the repository. Database
rules surface as ``IntegrityError`` and are mapped to HTTP errors by the routes, because that
mapping is HTTP-specific. Only ids and field names are logged, never values.
"""

from __future__ import annotations

import logging
import uuid

from mckesson_db.models import AuthGroup, AuthGroupPermission, AuthPermission, UserGroup

from app.access_repository import AccessRepository
from app.audit import changed_fields

log = logging.getLogger("user_service")


class AccessService:
    def __init__(self, repo: AccessRepository) -> None:
        self._repo = repo

    # --- permissions -------------------------------------------------------------------------

    async def create_permission(
        self, code: str, description: str | None, is_active: bool, actor: uuid.UUID | None
    ) -> AuthPermission:
        row = await self._repo.create_permission(code, description, is_active, actor)
        log.info("permission_created permission_uid=%s", row.uid)
        return row

    async def list_permissions(
        self, *, q: str | None, is_active: bool | None, limit: int, offset: int
    ) -> tuple[list[AuthPermission], int]:
        return await self._repo.list_permissions(
            q=q, is_active=is_active, limit=limit, offset=offset
        )

    async def get_permission(self, uid: uuid.UUID) -> AuthPermission | None:
        return await self._repo.get_permission(uid)

    async def update_permission(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> AuthPermission | None:
        row = await self._repo.update_permission(uid, changes, actor)
        if row is not None and changes:
            log.info("permission_updated permission_uid=%s fields=%s", uid, changed_fields(changes))
        return row

    async def delete_permission(self, uid: uuid.UUID) -> bool:
        deleted = await self._repo.delete_permission(uid)
        if deleted:
            log.info("permission_deleted permission_uid=%s", uid)
        return deleted

    # --- groups (roles) ----------------------------------------------------------------------

    async def create_group(
        self, group_name: str, description: str | None, is_active: bool, actor: uuid.UUID | None
    ) -> AuthGroup:
        row = await self._repo.create_group(group_name, description, is_active, actor)
        log.info("group_created group_uid=%s", row.uid)
        return row

    async def list_groups(
        self, *, q: str | None, is_active: bool | None, limit: int, offset: int
    ) -> tuple[list[AuthGroup], int]:
        return await self._repo.list_groups(q=q, is_active=is_active, limit=limit, offset=offset)

    async def get_group(self, uid: uuid.UUID) -> AuthGroup | None:
        return await self._repo.get_group(uid)

    async def update_group(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> AuthGroup | None:
        row = await self._repo.update_group(uid, changes, actor)
        if row is not None and changes:
            log.info("group_updated group_uid=%s fields=%s", uid, changed_fields(changes))
        return row

    async def delete_group(self, uid: uuid.UUID) -> bool:
        deleted = await self._repo.delete_group(uid)
        if deleted:
            log.info("group_deleted group_uid=%s", uid)
        return deleted

    # --- group <-> permission ----------------------------------------------------------------

    async def list_group_permissions(self, uid: uuid.UUID) -> list[AuthGroupPermission] | None:
        return await self._repo.list_group_permissions(uid)

    async def set_group_permissions(
        self, uid: uuid.UUID, permission_uids: list[uuid.UUID], actor: uuid.UUID | None
    ) -> list[AuthGroupPermission] | None:
        result = await self._repo.set_group_permissions(uid, permission_uids, actor)
        if result is None:
            return None
        log.info(
            "group_permissions_set group_uid=%s added=%d removed=%d",
            uid,
            result.added,
            result.removed,
        )
        return result.rows

    async def add_group_permission(
        self, uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> AuthGroupPermission | None:
        row = await self._repo.add_group_permission(uid, permission_uid, actor)
        if row is not None:
            log.info("group_permission_added group_uid=%s permission_uid=%s", uid, permission_uid)
        return row

    async def remove_group_permission(self, uid: uuid.UUID, permission_uid: uuid.UUID) -> bool:
        removed = await self._repo.remove_group_permission(uid, permission_uid)
        if removed:
            log.info("group_permission_removed group_uid=%s permission_uid=%s", uid, permission_uid)
        return removed

    # --- role assignments (user_group) -------------------------------------------------------

    async def assign(
        self,
        user_uid: uuid.UUID,
        group_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        actor: uuid.UUID | None,
    ) -> UserGroup:
        row = await self._repo.assign(user_uid, group_uid, tenant_uid, actor)
        log.info(
            "role_assigned user_uid=%s group_uid=%s tenant_uid=%s actor_uid=%s",
            user_uid,
            group_uid,
            tenant_uid,
            actor,
        )
        return row

    async def list_assignments(
        self,
        *,
        user_uid: uuid.UUID | None,
        group_uid: uuid.UUID | None,
        tenant_uid: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[UserGroup], int]:
        return await self._repo.list_assignments(
            user_uid=user_uid,
            group_uid=group_uid,
            tenant_uid=tenant_uid,
            limit=limit,
            offset=offset,
        )

    async def get_assignment(self, uid: uuid.UUID) -> UserGroup | None:
        return await self._repo.get_assignment(uid)

    async def revoke(self, uid: uuid.UUID, actor: uuid.UUID | None) -> bool:
        # Read first: the ids for the audit line are gone once the row is deleted.
        assignment = await self._repo.get_assignment(uid)
        if assignment is None:
            return False
        user_uid, group_uid, tenant_uid = (
            assignment.user_uid,
            assignment.group_uid,
            assignment.tenant_uid,
        )
        revoked = await self._repo.revoke(uid, actor)
        if revoked:
            log.info(
                "role_revoked user_uid=%s group_uid=%s tenant_uid=%s actor_uid=%s",
                user_uid,
                group_uid,
                tenant_uid,
                actor,
            )
        return revoked

    # --- effective access --------------------------------------------------------------------

    async def access(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID
    ) -> tuple[list[str], list[str]] | None:
        return await self._repo.access(uid, tenant_uid)
