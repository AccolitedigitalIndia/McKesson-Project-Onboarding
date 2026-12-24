"""The staff role whose dashboard a person is working in ("the current view").

A staff member may hold several roles. The role is not sent in the address or the request: the
server remembers it with the session (``onboard.user_session.view_role``) and every call reads it
back. It is only a selector among the roles the person holds: ``queue_roles`` ignores a value they
no longer hold (an administrator took the role away), so a stale value costs nothing and grants
nothing. With no session row to write to (the in-process login and the local mock staff, which keep
no ``user_session`` row) the choice is kept in this process's memory for that person.
"""

from __future__ import annotations

import uuid

from authz_core import Caller
from mckesson_db.models.session import UserSession
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

# In-memory fallback, per person: only for sessions that have no database row.
_MEMORY: dict[uuid.UUID, str] = {}


async def read_view_role(
    db: AsyncSession | None, user_uid: uuid.UUID, session_uid: uuid.UUID | None
) -> str | None:
    """The saved role of this session, or None when none was chosen."""
    if db is None or session_uid is None:
        return _MEMORY.get(user_uid)
    return await db.scalar(select(UserSession.view_role).where(UserSession.uid == session_uid))


class ViewStore:
    """Saves the person's choice. Replaced in tests."""

    def __init__(self, db: AsyncSession | None, caller: Caller) -> None:
        self._db = db
        self._caller = caller

    async def save(self, role: str) -> None:
        user_uid, session_uid = self._caller.user_uid, self._caller.session_uid
        assert user_uid is not None  # an interceptor-verified user route
        if self._db is None or session_uid is None:
            _MEMORY[user_uid] = role
            return
        await self._db.execute(
            update(UserSession).where(UserSession.uid == session_uid).values(view_role=role)
        )
        await self._db.commit()


def reset_memory_views() -> None:
    """Forget every in-memory choice (tests)."""
    _MEMORY.clear()
