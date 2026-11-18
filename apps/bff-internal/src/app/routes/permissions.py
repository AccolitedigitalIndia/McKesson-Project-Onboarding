"""Permission-matrix sync (testing endpoint).

POST /permissions/sync  {email, groups[]}
  1. no matching groups            -> 403
  2. matching groups, no actions   -> 403
  3. otherwise replace the user's rows in `user_actions` with the unique
     actions of the matched groups (blind delete, then insert, one transaction).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from app.db.engine import get_sessionmaker, is_db_enabled
from app.db.models import actions, group_actions, groups, staff_users, user_actions
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/permissions", tags=["permissions"])


class SyncRequest(BaseModel):
    email: EmailStr
    groups: list[str] = Field(min_length=1)


class SyncResponse(BaseModel):
    email: str
    groups: list[str]
    actions: list[str]


async def get_session() -> AsyncIterator[AsyncSession]:
    if not is_db_enabled():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    async with get_sessionmaker()() as session:
        yield session


@router.post("/sync", response_model=SyncResponse)
async def sync_permissions(
    body: SyncRequest, session: Annotated[AsyncSession, Depends(get_session)]
) -> SyncResponse:
    requested = sorted({g.strip() for g in body.groups if g.strip()})

    matched = (
        await session.execute(
            select(groups.c.id, groups.c.name).where(groups.c.name.in_(requested))
        )
    ).all()
    if not matched:
        raise HTTPException(status_code=403, detail="No matching groups found")

    rows = (
        await session.execute(
            select(actions.c.id, actions.c.name)
            .join(group_actions, group_actions.c.action_id == actions.c.id)
            .where(group_actions.c.group_id.in_([m.id for m in matched]))
            .distinct()
        )
    ).all()
    if not rows:
        raise HTTPException(status_code=403, detail="No actions mapped to the given groups")

    email = str(body.email)
    # The reads above opened an implicit transaction; end it so the write block
    # below is one atomic unit (delete + insert commit together or not at all).
    await session.rollback()
    async with session.begin():
        user_id = (
            await session.execute(
                select(staff_users.c.id).where(func.lower(staff_users.c.email) == email.lower())
            )
        ).scalar_one_or_none()
        if user_id is None:  # testing convenience: the real flow creates staff at first login
            user_id = (
                await session.execute(
                    insert(staff_users)
                    .values(
                        idp_user_id=f"test:{email.lower()}",
                        name=email.split("@")[0],
                        email=email,
                    )
                    .returning(staff_users.c.id)
                )
            ).scalar_one()

        await session.execute(delete(user_actions).where(user_actions.c.user_id == user_id))
        await session.execute(
            insert(user_actions), [{"user_id": user_id, "action_id": r.id} for r in rows]
        )

    return SyncResponse(
        email=email,
        groups=sorted(m.name for m in matched),
        actions=sorted(r.name for r in rows),
    )
