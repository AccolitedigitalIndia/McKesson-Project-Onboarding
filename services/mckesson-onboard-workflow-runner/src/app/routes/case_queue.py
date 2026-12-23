"""The cases a person may see: the list the staff queue is built from.

``GET /cases/visible``  the cases the caller may open, each with the reason it is theirs. The rule
is ``app.visibility`` (tenant scope first, then: a full-view role, the case's owner, a task they
may see open on it, or a task for their department or role now or once): there is no second rule
here, so the queue, the case page and the task list agree. A case with no open task is listed when
the caller is a full-view role (the Onboarding Team Lead, an administrator, the super tenant) or
its owner (the Team Lead assigned it to them); any other person sees a case only through a task.

Registered before the console's ``/cases/{onboarding_id}`` (``app.main``) so that ``visible`` is
never read as a case id.
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.permissions import VIEW
from app.visibility import build_viewer, visible_cases

log = get_logger(__name__)
router = APIRouter(tags=["cases"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


class VisibleCaseOut(BaseModel):
    case_id: uuid.UUID
    # why the caller sees it: full_view, owner, open_task, task_history
    reasons: list[str]


@router.get("/cases/visible", response_model=list[VisibleCaseOut])
@trusted_service_for(BFF_INTERNAL)
async def list_visible_cases(
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*VIEW))],
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
    case_id: uuid.UUID | None = None,
) -> list[VisibleCaseOut]:
    """The cases the caller may open, newest first, one page (`limit` from `offset`), or just
    `case_id` when given. Only cases of the caller's tenants (``X-Tenant-Scope``, ADR-0008; no
    scope, none), narrowed by their roles (``app.visibility``). A caller that is not a person
    sees none."""
    started = time.perf_counter()
    viewer = await build_viewer(session, person, scope)
    cases = await visible_cases(session, viewer, limit, offset, case_id)
    log.info(
        "visible_cases_listed",
        count=len(cases),
        full_view=viewer.full,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return [VisibleCaseOut(case_id=c.case_uid, reasons=list(c.reasons)) for c in cases]
