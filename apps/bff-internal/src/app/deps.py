"""Shared request dependencies: the database session and the signed-in staff member."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from app.authz_wiring import STAFF_ROW_STATE, StaffRow
from app.db.engine import get_sessionmaker, is_db_enabled
from authz_core import Caller, get_caller
from fastapi import Depends, HTTPException, Request
from mckesson_db import INTERNAL_TENANT_UID
from mckesson_db.access import load_staff_access
from onboard_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def get_session() -> AsyncIterator[AsyncSession]:
    if not is_db_enabled():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    async with get_sessionmaker()() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_session)]


@dataclass(frozen=True)
class StaffContext:
    """The signed-in staff member and what the portal lets them do (read fresh on every request,
    so a role an admin removes stops working at once)."""

    user_uid: uuid.UUID
    email: str
    name: str
    groups: tuple[str, ...]
    permissions: tuple[str, ...]

    def has(self, permission: str) -> bool:
        return permission in self.permissions


async def current_staff(
    request: Request, caller: Annotated[Caller, Depends(get_caller)], db: DbSession
) -> StaffContext:
    """Who is calling and what they may do: a read of their existing row and their roles, never a
    write. The interceptor has already verified the person (an active, pre-provisioned internal
    user); the portal's own tables (assigned by an admin) say what they may do. Okta groups are
    not used. A staff member with no role gets empty ``groups`` and ``permissions``."""
    row = getattr(request.state, STAFF_ROW_STATE, None)
    if caller.user_uid is None or not isinstance(row, StaffRow) or row.user_uid != caller.user_uid:
        # Never: the interceptor sets both. Fail closed rather than guess who this is.
        log.error("staff_context_missing")
        raise HTTPException(status_code=401, detail="Not authenticated")
    access = await load_staff_access(db, caller.user_uid, INTERNAL_TENANT_UID)
    return StaffContext(
        user_uid=caller.user_uid,
        email=row.email,
        name=row.display_name,
        groups=access.groups,
        permissions=access.permissions,
    )


Staff = Annotated[StaffContext, Depends(current_staff)]
