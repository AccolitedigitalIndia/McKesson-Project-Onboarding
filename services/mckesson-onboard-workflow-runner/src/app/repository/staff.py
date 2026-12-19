"""The users who hold a role (internal or external, by the role's type): whom a person may pick for
a task (the owner of a case), and who may do a team's work."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Staff:
    user_uid: uuid.UUID
    display_name: str
    role: str


class StaffRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def with_role(self, role: str, scope: TenantScope | None = None) -> list[Staff]:
        """The active users of the role's own type (an internal role: staff; an external role: a
        customer contact) who hold the role in at least one tenant, by name. With a
        ``scope`` only those who belong to a tenant it allows (no tenants: nobody)."""
        if scope is not None and not scope.everything and not scope.tenant_uids:
            return []
        limit = scope is not None and not scope.everything
        rows = await self.session.execute(
            text(
                'SELECT DISTINCT u.uid, u.display_name FROM onboard."user" u '
                "JOIN onboard.user_group ug ON ug.user_uid = u.uid "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE g.group_name = :r AND g.is_active AND u.user_type = g.role_type "
                "AND u.status = 'active' "
                + (
                    "AND EXISTS (SELECT 1 FROM onboard.user_tenant ut "
                    "WHERE ut.user_uid = u.uid AND ut.tenant_uid = ANY(:t)) "
                    if limit
                    else ""
                )
                + "ORDER BY u.display_name, u.uid"
            ),
            {"r": role, **({"t": sorted(scope.tenant_uids)} if limit and scope else {})},
        )
        return [Staff(r[0], str(r[1]), role) for r in rows]

    async def holds(
        self, user_uid: uuid.UUID | None, role: str, scope: TenantScope | None = None
    ) -> bool:
        """Whether the user holds the role (in a tenant ``scope`` allows, when one is given)."""
        if user_uid is None:
            return False
        return any(s.user_uid == user_uid for s in await self.with_role(role, scope))
