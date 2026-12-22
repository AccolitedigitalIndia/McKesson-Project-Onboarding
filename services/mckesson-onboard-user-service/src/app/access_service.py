"""Business logic between the access routes and ``AccessRepository``.

Routes call this class, never the repository. Logging lives here, not in the repository: one
structured event per successful write, with ids and field names (never values) and the
``duration_ms`` of the database call. Database rules surface as ``IntegrityError`` and are mapped
to HTTP errors by the routes, because that mapping is HTTP-specific. Reads are covered by the
per-request line the correlation middleware writes; the workflow runner's reads (``role_members``,
``is_staff_of_tenant``) add one line with counts, never names.
"""

from __future__ import annotations

import uuid

from mckesson_db.constants import RoleType
from mckesson_db.models import AuthGroup, AuthGroupPermission, AuthPermission, UserGroup
from mckesson_logging import get_logger

from app.access_repository import AccessRepository
from app.audit import Stopwatch, changed_fields

log = get_logger(__name__)


class AccessService:
    def __init__(self, repo: AccessRepository) -> None:
        self._repo = repo

    # --- permissions -------------------------------------------------------------------------

    async def create_permission(
        self, code: str, description: str | None, is_active: bool, actor: uuid.UUID | None
    ) -> AuthPermission:
        watch = Stopwatch()
        row = await self._repo.create_permission(code, description, is_active, actor)
        log.info("permission_created", permission_uid=row.uid, duration_ms=watch.ms)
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
        watch = Stopwatch()
        row = await self._repo.update_permission(uid, changes, actor)
        if row is not None and changes:
            log.info(
                "permission_updated",
                permission_uid=uid,
                fields=changed_fields(changes),
                duration_ms=watch.ms,
            )
        return row

    async def deactivate_permission(self, uid: uuid.UUID, actor: uuid.UUID | None) -> bool:
        watch = Stopwatch()
        done = await self._repo.deactivate_permission(uid, actor)
        if done:
            log.info(
                "permission_deactivated", permission_uid=uid, actor_uid=actor, duration_ms=watch.ms
            )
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
        watch = Stopwatch()
        row = await self._repo.create_group(group_name, role_type, description, is_active, actor)
        log.info("group_created", group_uid=row.uid, role_type=role_type, duration_ms=watch.ms)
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
        watch = Stopwatch()
        row = await self._repo.update_group(uid, changes, actor)
        if row is not None and changes:
            log.info(
                "group_updated",
                group_uid=uid,
                fields=changed_fields(changes),
                duration_ms=watch.ms,
            )
        return row

    async def deactivate_group(self, uid: uuid.UUID, actor: uuid.UUID | None) -> bool:
        watch = Stopwatch()
        done = await self._repo.deactivate_group(uid, actor)
        if done:
            log.info("group_deactivated", group_uid=uid, actor_uid=actor, duration_ms=watch.ms)
        return done

    # --- group <-> permission ----------------------------------------------------------------

    async def list_group_permissions(self, uid: uuid.UUID) -> list[AuthGroupPermission] | None:
        return await self._repo.list_group_permissions(uid)

    async def set_group_permissions(
        self, uid: uuid.UUID, permission_uids: list[uuid.UUID], actor: uuid.UUID | None
    ) -> list[AuthGroupPermission] | None:
        watch = Stopwatch()
        result = await self._repo.set_group_permissions(uid, permission_uids, actor)
        if result is None:
            return None
        log.info(
            "group_permissions_set",
            group_uid=uid,
            added=result.added,
            removed=result.removed,
            duration_ms=watch.ms,
        )
        return result.rows

    async def add_group_permission(
        self, uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> AuthGroupPermission | None:
        watch = Stopwatch()
        row = await self._repo.add_group_permission(uid, permission_uid, actor)
        if row is not None:
            log.info(
                "group_permission_added",
                group_uid=uid,
                permission_uid=permission_uid,
                duration_ms=watch.ms,
            )
        return row

    async def remove_group_permission(
        self, uid: uuid.UUID, permission_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> bool:
        watch = Stopwatch()
        removed = await self._repo.remove_group_permission(uid, permission_uid, actor)
        if removed:
            log.info(
                "group_permission_deactivated",
                group_uid=uid,
                permission_uid=permission_uid,
                duration_ms=watch.ms,
            )
        return removed

    # --- role assignments (user_group) -------------------------------------------------------

    async def assign(
        self,
        user_uid: uuid.UUID,
        group_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        actor: uuid.UUID | None,
    ) -> UserGroup:
        watch = Stopwatch()
        row = await self._repo.assign(user_uid, group_uid, tenant_uid, actor)
        log.info(
            "role_assigned",
            user_uid=user_uid,
            group_uid=group_uid,
            tenant_uid=tenant_uid,
            actor_uid=actor,
            duration_ms=watch.ms,
        )
        return row

    async def list_assignments(
        self,
        *,
        user_uids: list[uuid.UUID] | None,
        group_uid: uuid.UUID | None,
        tenant_uid: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[UserGroup], int]:
        return await self._repo.list_assignments(
            user_uids=user_uids,
            group_uid=group_uid,
            tenant_uid=tenant_uid,
            limit=limit,
            offset=offset,
        )

    async def get_assignment(self, uid: uuid.UUID) -> UserGroup | None:
        return await self._repo.get_assignment(uid)

    async def revoke(self, uid: uuid.UUID, actor: uuid.UUID | None) -> bool:
        watch = Stopwatch()
        revoked = await self._repo.revoke(uid, actor)  # one statement; the ids come back with it
        if revoked is None:
            return False
        log.info(
            "role_assignment_deactivated",
            user_uid=revoked.user_uid,
            group_uid=revoked.group_uid,
            tenant_uid=revoked.tenant_uid,
            actor_uid=actor,
            duration_ms=watch.ms,
        )
        return True

    # --- effective access --------------------------------------------------------------------

    async def role_types(self, role: str) -> set[RoleType]:
        return await self._repo.role_types(role)

    async def role_members(
        self, role: str, tenant_uids: list[uuid.UUID] | None
    ) -> list[tuple[uuid.UUID, str]]:
        watch = Stopwatch()
        rows = await self._repo.role_members(role, tenant_uids)
        log.info(
            "role_members_listed",
            role=role,
            tenant_count=None if tenant_uids is None else len(tenant_uids),
            returned=len(rows),
            duration_ms=watch.ms,
        )
        return rows

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        watch = Stopwatch()
        eligible = await self._repo.is_staff_of_tenant(user_uid, tenant_uid)
        log.debug(
            "staff_check_done",
            user_uid=user_uid,
            tenant_uid=tenant_uid,
            eligible=eligible,
            duration_ms=watch.ms,
        )
        return eligible

    async def access(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID | None
    ) -> tuple[list[str], list[str]] | None:
        return await self._repo.access(uid, tenant_uid)
