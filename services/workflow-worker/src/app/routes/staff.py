"""``GET /staff?role=``: the active internal users who hold a role, to pick from.

For a task that asks the person to name a user (the owner of a case). It gives the id and the
display name, never an email. 422: no role named.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from onboard_logging import get_logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.repository.staff import StaffRepository

log = get_logger(__name__)
router = APIRouter(tags=["staff"])
Session = Annotated[AsyncSession, Depends(get_session)]


class StaffOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: str


@router.get("/staff", response_model=list[StaffOut])
async def list_staff(
    session: Session, role: Annotated[str, Query(min_length=1, max_length=100)]
) -> list[StaffOut]:
    found = await StaffRepository(session).with_role(role)
    log.info("staff_listed", role=role, count=len(found))
    return [StaffOut(user_id=s.user_uid, display_name=s.display_name, role=s.role) for s in found]
