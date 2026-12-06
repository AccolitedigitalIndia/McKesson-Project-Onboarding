"""``POST /onboardings/{id}/wake``: evaluate one onboarding now, because a timer of it is due.

For whatever schedules the timers (see ``runtime/timers.py``). It is safe to call at any time and
more than once: the controller fires only the timers that are due, once each. 404: no such
onboarding. 200 with ``evaluated`` false: another worker holds the onboarding and will see what is
due. A failed evaluation is a 500 and keeps nothing.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.runtime.timers import wake_onboarding

router = APIRouter(tags=["wake"])
Session = Annotated[AsyncSession, Depends(get_session)]


class Woken(BaseModel):
    onboarding_id: uuid.UUID
    evaluated: bool


@router.post("/onboardings/{onboarding_id}/wake", response_model=Woken)
async def wake(onboarding_id: uuid.UUID, session: Session, request: Request) -> Woken:
    exists = (
        await session.execute(
            text("SELECT 1 FROM runtime.onboarding_case WHERE uid = :u"), {"u": onboarding_id}
        )
    ).first()
    if exists is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    evaluated = await wake_onboarding(
        request.app.state.session_factory, request.app.state.handler, onboarding_id
    )
    return Woken(onboarding_id=onboarding_id, evaluated=evaluated)
