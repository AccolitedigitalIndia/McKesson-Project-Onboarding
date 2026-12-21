"""The department case view of a case.

``GET /cases/{case_id}/view``  the case as the caller's role sees it. A department user gets the
published template of their role: the header fields and the data fields it lists, and nothing else
(mode ``department``). The Onboarding Team Lead, an administrator, a super-tenant member and the
owner of the case get mode ``full``: the caller shows the whole case, and ``detail`` carries what
Step 1 produced (``app.case_detail``: status reason, owner, released, readiness, HIN, a summary of
each lookup, the notes of the tasks). A department view never has a ``detail``; a full view whose
detail cannot be built now (the configurator is down, the pinned snapshot is not valid) is still
answered, with ``detail`` null (``case_detail_unavailable``). 404: no such case,
one the caller may not open, or a role with no template.

The templates (and their editing, ``/case-views`` on the staff API) are the configurator-service's:
this reads the published one through ``app.config_client``.
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Any, Literal

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.snapshot import SnapshotError

from app.callers import BFF_INTERNAL
from app.case_detail import CaseDetail, build_case_detail
from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.permissions import VIEW
from app.repository.case_views import CaseViewRepository
from app.visibility import Viewer, build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["case-views"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


class CaseViewOut(BaseModel):
    mode: Literal["department", "full"]
    case_id: uuid.UUID
    template_code: str | None = None
    header: dict[str, Any]
    fields: list[dict[str, Any]] = []
    detail: CaseDetail | None = None  # full mode only


async def detail_or_none(
    session: AsyncSession, case_id: uuid.UUID, viewer: Viewer
) -> CaseDetail | None:
    """The case's detail, or None when it cannot be built now: the rest of the full view is still
    shown. Only the known "not now" failures are absorbed; anything else stays an error."""
    try:
        return await build_case_detail(session, case_id, viewer)
    except (ConfigUnavailable, SnapshotError) as exc:
        error_type = type(exc).__name__
    except ApiError as exc:
        if exc.code != "snapshot_invalid":
            raise
        error_type = exc.code
    log.warning("case_detail_unavailable", case_id=str(case_id), error_type=error_type)
    return None


# what a role with no template of its own sees of a case (no progress, no data fields)
BASIC_HEADER = ("customer_name", "case_id", "status")


@router.get("/cases/{case_id}/view", response_model=CaseViewOut)
@trusted_service_for(BFF_INTERNAL)
async def case_view(
    case_id: uuid.UUID,
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*VIEW))],
) -> CaseViewOut:
    started = time.perf_counter()
    viewer = await build_viewer(session, person, scope)
    if not await case_visible(session, case_id, viewer):
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="case_not_visible",
            case_id=str(case_id),
        )
        raise ApiError(404, "case_not_found", "No such case")
    repo = CaseViewRepository(session)
    owner = (
        await session.execute(
            text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :c"),
            {"c": case_id},
        )
    ).scalar_one_or_none()
    if viewer.full or (viewer.uid is not None and owner == viewer.uid):
        header = await repo.header(case_id, None)
        shown = {k: v for k, v in header.items() if k != "own_progress"}
        detail = await detail_or_none(session, case_id, viewer)
        log.info(
            "case_view_read",
            case_id=str(case_id),
            mode="full",
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return CaseViewOut(mode="full", case_id=case_id, header=shown, detail=detail)
    templates = await current_catalog().case_view_templates(sorted(viewer.roles))
    if not templates:
        if viewer.departments:
            log.warning("case_view_missing", case_id=str(case_id))
            raise ApiError(404, "no_case_view", "No case view is set up for your role")
        # a role that addresses tasks by role alone (not a department): it may open the case it has
        # a task on (``case_condition``) and sees the plain header, no data fields
        header = await repo.header(case_id, None)
        log.info(
            "case_view_read",
            case_id=str(case_id),
            mode="header_only",
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return CaseViewOut(
            mode="department",
            case_id=case_id,
            header={k: header[k] for k in BASIC_HEADER},
            fields=[],
        )
    # a person with roles in several departments sees the fields of all their templates
    header_keys = list(dict.fromkeys(k for t in templates for k in t.header_fields))
    # a field reclassified since the template was published is no longer shown
    fields = list({f.key: f for t in templates for f in t.fields if f.showable}.values())
    departments = sorted({t.department for t in templates if t.department})
    template_code = ",".join(t.code for t in templates)
    header = await repo.header(case_id, departments)
    values = await repo.values(case_id, [f.key for f in fields])
    log.info(
        "case_view_read",
        case_id=str(case_id),
        mode="department",
        template_code=template_code,
        version_nos=[t.version_no for t in templates],
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return CaseViewOut(
        mode="department",
        case_id=case_id,
        template_code=template_code,
        header={k: header[k] for k in header_keys if k in header},
        fields=[
            {"key": f.key, "label": f.label, "data_type": f.data_type, "value": values.get(f.key)}
            for f in fields
        ],
    )
