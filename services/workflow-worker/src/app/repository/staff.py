"""The internal users who hold a role: whom a person may pick for a task (the owner of a case)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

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

    async def with_role(self, role: str) -> list[Staff]:
        """The active internal users who hold the role in at least one tenant, by name."""
        rows = await self.session.execute(
            text(
                'SELECT DISTINCT u.uid, u.display_name FROM onboard."user" u '
                "JOIN onboard.user_group ug ON ug.user_uid = u.uid "
                "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                "WHERE g.group_name = :r AND g.is_active AND u.user_type = 'internal' "
                "AND u.status = 'active' ORDER BY u.display_name, u.uid"
            ),
            {"r": role},
        )
        return [Staff(r[0], str(r[1]), role) for r in rows]

    async def holds(self, user_uid: uuid.UUID | None, role: str) -> bool:
        if user_uid is None:
            return False
        return any(s.user_uid == user_uid for s in await self.with_role(role))
