"""Shared request dependencies: the database session and the signed-in staff member."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from app.db.engine import get_sessionmaker, is_db_enabled
from app.route_audit import authorizing
from auth_core.session_login import CurrentSession
from fastapi import Depends, HTTPException
from mckesson_db import INTERNAL_TENANT_UID
from mckesson_db.access import load_staff_access
from mckesson_db.constants import UserStatus, UserType
from mckesson_db.models import User, UserTenant
from onboard_logging import get_logger
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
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
    groups: tuple[str, ...]
    permissions: tuple[str, ...]

    def has(self, permission: str) -> bool:
        return permission in self.permissions


async def _staff_user(session: AsyncSession, email: str) -> User:
    """The internal user with this email, created on their first sign-in (no role yet).

    Staff are matched by email: the database holds at most one internal user per address
    (``user_internal_email_idx``). The advisory lock serialises two first requests for one
    address so they cannot both try to create it.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(lower(:email)))"), {"email": email}
    )
    user = await session.scalar(
        select(User).where(
            func.lower(User.email) == email.lower(), User.user_type == UserType.INTERNAL
        )
    )
    if user is not None:
        return user
    user = User(
        user_type=UserType.INTERNAL,
        email=email,
        display_name=email.split("@")[0],
        tenant_links=[UserTenant(tenant_uid=INTERNAL_TENANT_UID)],  # staff: McKesson only
    )
    try:
        async with session.begin_nested():
            session.add(user)
            await session.flush()  # the database generates the uid
    except IntegrityError:
        # Another request created this person first (the unique index caught it): use that row.
        existing = await session.scalar(
            select(User).where(
                func.lower(User.email) == email.lower(), User.user_type == UserType.INTERNAL
            )
        )
        if existing is None:
            raise
        return existing
    log.info("staff_user_created", user_uid=str(user.uid))
    return user


async def current_staff(session: CurrentSession, db: DbSession) -> StaffContext:
    """Who is calling and what they may do: the sign-in proves who they are; the portal's own
    tables (assigned by an admin) say what they may do. Okta groups are not used."""
    email = session.email.strip()
    if not email:
        raise HTTPException(status_code=403, detail="No email on the sign-in")
    user = await _staff_user(db, email)
    if user.status == UserStatus.DISABLED:
        log.warning("staff_disabled_denied", user_uid=str(user.uid))
        raise HTTPException(status_code=403, detail="Account disabled")
    access = await load_staff_access(db, user.uid, INTERNAL_TENANT_UID)
    await db.commit()  # keeps a first-sign-in user; ends the read transaction
    return StaffContext(
        user_uid=user.uid,
        email=email,
        groups=access.groups,
        permissions=access.permissions,
    )


Staff = Annotated[StaffContext, Depends(current_staff)]


def require_permission(code: str) -> Callable[..., Awaitable[StaffContext]]:
    """A dependency that lets the request through only for staff holding ``code``."""

    async def _check(staff: Staff) -> StaffContext:
        if not staff.has(code):
            log.warning("permission_denied", user_uid=str(staff.user_uid), permission=code)
            raise HTTPException(status_code=403, detail="Not allowed")
        return staff

    return authorizing(_check)
