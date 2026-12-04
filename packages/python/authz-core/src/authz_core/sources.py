"""The two things a service supplies to the interceptor: who is calling, and what they may do."""

from __future__ import annotations

from typing import Protocol

from fastapi import Request
from mckesson_db.access import load_permission_codes
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from authz_core.types import Caller


class CallerResolver(Protocol):
    """Turns a request's credentials into a ``Caller``. One per service (cookie, token, API key).

    Raises ``HTTPException(401)`` for missing or invalid credentials and ``HTTPException(503)``
    when its own store fails. ``trusted_only`` is True on a ``@trusted_service`` route: only the
    service credential counts there, a user's does not.
    """

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller: ...


class PermissionSource(Protocol):
    """Where a user's permission codes are read from, on every call."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        """The user's codes (empty when they hold none); None when there is no user row."""
        ...


class DbPermissionSource:
    """The permission matrix in the database, through ``mckesson_db.access``: one short
    read-only session per call, so a removed role stops working at once."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        if caller.user_uid is None or caller.user_type is None:
            return None
        async with self._sessionmaker() as db:  # reads only: closing the session releases it
            return await load_permission_codes(db, caller.user_uid, caller.user_type)
