"""Permission-matrix sync (testing endpoint).

POST /permissions/sync  {email, groups[]}

  1. none of the groups match               -> 403
  2. matched groups have no active actions  -> 403
  3. otherwise replace the user's rows in `onboard.user_permission` with the
     unique permissions of the matched groups (blind delete, then insert, in
     one transaction).

Uses the shared models in `mckesson_db` (packages/python/db-migrations):

    User                  onboard."user"                 (user_type 'internal' only here)
    AuthGroup             onboard.auth_group             the group / role, matched by group_name
    AuthPermission        onboard.auth_permission        the action, by code
    AuthGroupPermission   onboard.auth_group_permission  group -> action mapping
    UserPermission        onboard.user_permission        the user's effective actions
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from app.db.engine import get_sessionmaker, is_db_enabled
from fastapi import APIRouter, Depends, HTTPException
from mckesson_db import INTERNAL_TENANT_UID
from mckesson_db.constants import UserType
from mckesson_db.models import (
    AuthGroup,
    AuthGroupPermission,
    AuthPermission,
    User,
    UserPermission,
    UserTenant,
)
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/permissions", tags=["permissions"])


class SyncRequest(BaseModel):
    email: EmailStr
    groups: list[str]

    @field_validator("groups")
    @classmethod
    def _clean_groups(cls, value: list[str]) -> list[str]:
        names = sorted({g.strip() for g in value if g.strip()})
        if not names:
            raise ValueError("at least one group name is required")
        return names


class SyncResponse(BaseModel):
    email: str
    groups: list[str]
    actions: list[str]


async def get_session() -> AsyncIterator[AsyncSession]:
    if not is_db_enabled():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    async with get_sessionmaker()() as session:
        yield session


async def _internal_user_uid(session: AsyncSession, email: str) -> uuid.UUID:
    """The internal user with this email, created if there is none (test convenience)."""
    users = (
        await session.scalars(select(User).where(func.lower(User.email) == email.lower()))
    ).all()
    internal = [u for u in users if u.user_type == UserType.INTERNAL]
    if len(internal) > 1:
        raise HTTPException(status_code=409, detail="More than one internal user has this email")
    if internal:
        return internal[0].uid
    if users:
        raise HTTPException(status_code=403, detail="Permissions apply to internal users only")
    user = User(
        user_type=UserType.INTERNAL,
        email=email,
        display_name=email.split("@")[0],
        tenant_links=[UserTenant(tenant_uid=INTERNAL_TENANT_UID)],  # internal users: McKesson only
    )
    session.add(user)
    await session.flush()  # the database generates the uids
    return user.uid


@router.post("/sync", response_model=SyncResponse)
async def sync_permissions(
    body: SyncRequest, session: Annotated[AsyncSession, Depends(get_session)]
) -> SyncResponse:
    email = str(body.email)
    async with session.begin():
        groups = (
            await session.scalars(
                select(AuthGroup).where(AuthGroup.is_active, AuthGroup.group_name.in_(body.groups))
            )
        ).all()
        if not groups:
            raise HTTPException(status_code=403, detail="No matching groups found")

        permissions = (
            await session.scalars(
                select(AuthPermission)
                .join(AuthGroupPermission, AuthGroupPermission.permission_uid == AuthPermission.uid)
                .where(
                    AuthPermission.is_active,
                    AuthGroupPermission.group_uid.in_([g.uid for g in groups]),
                )
                .distinct()
            )
        ).all()
        if not permissions:
            raise HTTPException(status_code=403, detail="No actions mapped to the given groups")

        # Email is not unique in onboard."user": serialise calls for the same email so two
        # first-time requests cannot both create a user.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(lower(:email)))"), {"email": email}
        )
        user_uid = await _internal_user_uid(session, email)

        await session.execute(delete(UserPermission).where(UserPermission.user_uid == user_uid))
        session.add_all(
            UserPermission(user_uid=user_uid, permission_uid=p.uid) for p in permissions
        )

    return SyncResponse(
        email=email,
        groups=sorted(g.group_name for g in groups),
        actions=sorted(p.code for p in permissions),
    )
