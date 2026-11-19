"""Permission-matrix sync (testing endpoint).

POST /permissions/sync  {email, groups[]}

  1. none of the groups match               -> 403
  2. matched groups have no active actions  -> 403
  3. otherwise replace the user's rows in `onboard.user_permission` with the
     unique permissions of the matched groups (blind delete, then insert, in
     one transaction).

Tables (created by packages/python/db-migrations, migration 0003):
    onboard."user"                 the user          (user_type 'internal' only)
    onboard.auth_group             the group / role  (matched by group_name)
    onboard.auth_permission        the action        (code)
    onboard.auth_group_permission  group -> action mapping
    onboard.user_permission        the user's effective actions
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from app.db.engine import get_sessionmaker, is_db_enabled
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/permissions", tags=["permissions"])

# The reserved internal tenant (McKesson), seeded by migration 0003.
INTERNAL_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000000001")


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
    rows = (
        await session.execute(
            text('SELECT uid, user_type FROM onboard."user" WHERE lower(email) = lower(:email)'),
            {"email": email},
        )
    ).all()
    internal = [r.uid for r in rows if r.user_type == "internal"]
    if len(internal) > 1:
        raise HTTPException(status_code=409, detail="More than one internal user has this email")
    if internal:
        return internal[0]
    if rows:
        raise HTTPException(status_code=403, detail="Permissions apply to internal users only")
    return (
        await session.execute(
            text(
                'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name) '
                "VALUES ('internal', :tenant, :email, :name) RETURNING uid"
            ),
            {"tenant": INTERNAL_TENANT_UID, "email": email, "name": email.split("@")[0]},
        )
    ).scalar_one()


@router.post("/sync", response_model=SyncResponse)
async def sync_permissions(
    body: SyncRequest, session: Annotated[AsyncSession, Depends(get_session)]
) -> SyncResponse:
    email = str(body.email)
    async with session.begin():
        groups = (
            await session.execute(
                text(
                    "SELECT uid, group_name FROM onboard.auth_group "
                    "WHERE is_active AND group_name = ANY(:names)"
                ),
                {"names": body.groups},
            )
        ).all()
        if not groups:
            raise HTTPException(status_code=403, detail="No matching groups found")

        permissions = (
            await session.execute(
                text(
                    "SELECT DISTINCT p.uid, p.code "
                    "FROM onboard.auth_group_permission gp "
                    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
                    "WHERE p.is_active AND gp.group_uid = ANY(:group_uids)"
                ),
                {"group_uids": [g.uid for g in groups]},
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

        await session.execute(
            text("DELETE FROM onboard.user_permission WHERE user_uid = :user_uid"),
            {"user_uid": user_uid},
        )
        await session.execute(
            text(
                "INSERT INTO onboard.user_permission (user_uid, permission_uid) "
                "VALUES (:user_uid, :permission_uid)"
            ),
            [{"user_uid": user_uid, "permission_uid": p.uid} for p in permissions],
        )

    return SyncResponse(
        email=email,
        groups=sorted(g.group_name for g in groups),
        actions=sorted(p.code for p in permissions),
    )
