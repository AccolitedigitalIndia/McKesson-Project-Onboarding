"""The department case view and its templates.

``GET /cases/{case_id}/view``  the case as the caller's role sees it. A department user gets the
published template of their role: the header fields and the data fields it lists, and nothing else
(mode ``department``). The Onboarding Team Lead, an administrator, a super-tenant member and the
owner of the case get mode ``full``: the caller shows the whole case. 404: no such case, one the
caller may not open, or a role with no template.

``GET  /case-views``                  the templates and their published version
``GET  /case-views/{code}``           published, draft, roles, fields on offer
``PUT  /case-views/{code}/draft``     save the draft (name, header fields, data fields in order)
``POST /case-views/{code}/publish``   the draft becomes the published version (no second approval)

The edit routes need ``roles.manage`` (the administrator). A field that is personal data, or
classified ``confidential``/``restricted``, is refused with 422 on save and on publish. Each save
and each publish is written to ``config.config_change_log`` and logged (ids and field keys only).
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Any, Literal

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.permissions import CASE_VIEW_MANAGE, VIEW
from app.repository.case_views import HEADER_FIELDS, CaseViewRepository, TemplateRow
from app.visibility import build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["case-views"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]
Manager = Annotated[Actor | None, Depends(needs_any(*CASE_VIEW_MANAGE))]
SYSTEM = uuid.UUID(int=(1 << 128) - 1)


class FieldOut(BaseModel):
    key: str
    label: str
    data_type: str


class TemplateOut(BaseModel):
    code: str
    version_no: int
    status: str
    name: str
    department: str | None
    header_fields: list[str]
    fields: list[FieldOut]


class CaseViewOut(BaseModel):
    mode: Literal["department", "full"]
    case_id: uuid.UUID
    template_code: str | None = None
    header: dict[str, Any]
    fields: list[dict[str, Any]] = []


class SummaryOut(BaseModel):
    code: str
    name: str
    department: str | None
    published_version: int | None
    has_draft: bool


class TemplateDetailOut(BaseModel):
    code: str
    published: TemplateOut | None
    draft: TemplateOut | None
    roles: list[str]
    header_options: list[str]
    addable_fields: list[FieldOut]


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    header_fields: list[str]
    fields: list[str]


# what a role with no template of its own sees of a case (no progress, no data fields)
BASIC_HEADER = ("customer_name", "case_id", "status")


def _out(t: TemplateRow | None) -> TemplateOut | None:
    if t is None:
        return None
    return TemplateOut(
        code=t.code,
        version_no=t.version_no,
        status=t.status,
        name=t.name,
        department=t.department,
        header_fields=t.header_fields,
        fields=[FieldOut(key=f.key, label=f.label, data_type=f.data_type) for f in t.fields],
    )


def _repo(session: AsyncSession, person: Actor | None) -> CaseViewRepository:
    return CaseViewRepository(session, person.uid if person and person.uid else SYSTEM)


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
        log.warning("access_denied", reason="case_not_visible", case_id=str(case_id))
        raise ApiError(404, "case_not_found", "No such case")
    repo = _repo(session, person)
    owner = (
        await session.execute(
            text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :c"),
            {"c": case_id},
        )
    ).scalar_one_or_none()
    if viewer.full or (viewer.uid is not None and owner == viewer.uid):
        header = await repo.header(case_id, None)
        shown = {k: v for k, v in header.items() if k != "own_progress"}
        log.info(
            "case_view_read",
            case_id=str(case_id),
            mode="full",
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return CaseViewOut(mode="full", case_id=case_id, header=shown)
    templates = [
        t
        for code in await repo.codes_for_roles(sorted(viewer.roles))
        if (t := await repo.get(code, "published")) is not None
    ]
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
    fields = list({f.key: f for t in templates for f in t.fields}.values())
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


@router.get("/case-views", response_model=list[SummaryOut])
@trusted_service_for(BFF_INTERNAL)
async def list_case_views(session: Session, person: Manager) -> list[SummaryOut]:
    return [SummaryOut(**s) for s in await _repo(session, person).summaries()]


@router.get("/case-views/{code}", response_model=TemplateDetailOut)
@trusted_service_for(BFF_INTERNAL)
async def get_case_view(code: str, session: Session, person: Manager) -> TemplateDetailOut:
    repo = _repo(session, person)
    published = await repo.get(code, "published")
    draft = await repo.get(code, "draft")
    if published is None and draft is None:
        raise ApiError(404, "case_view_not_found", "No such case view")
    return TemplateDetailOut(
        code=code,
        published=_out(published),
        draft=_out(draft),
        roles=await repo.roles_of_template(code),
        header_options=list(HEADER_FIELDS),
        addable_fields=[
            FieldOut(key=f.key, label=f.label, data_type=f.data_type)
            for f in await repo.showable_fields()
        ],
    )


async def _check(repo: CaseViewRepository, header: list[str], keys: list[str]) -> None:
    bad_header = sorted(set(header) - set(HEADER_FIELDS))
    if bad_header or len(set(header)) != len(header):
        raise ApiError(422, "header_field_invalid", "A header field is unknown or repeated")
    if len(set(keys)) != len(keys):
        raise ApiError(422, "field_repeated", "A field is listed twice")
    refused = await repo.not_showable(keys)
    if refused:
        log.warning("case_view_field_refused", fields=refused)
        raise ApiError(
            422,
            "field_not_allowed",
            "A field does not exist or may not be shown to a department: " + ", ".join(refused),
        )


@router.put("/case-views/{code}/draft", response_model=TemplateOut)
@trusted_service_for(BFF_INTERNAL)
async def save_draft(code: str, body: DraftIn, session: Session, person: Manager) -> TemplateOut:
    started = time.perf_counter()
    repo = _repo(session, person)
    if await repo.get(code, "published") is None and await repo.get(code, "draft") is None:
        raise ApiError(404, "case_view_not_found", "No such case view")
    await _check(repo, body.header_fields, body.fields)
    draft = await repo.save_draft(code, body.name, body.header_fields, body.fields)
    await session.commit()
    log.info(
        "case_view_draft_saved",
        code=code,
        version_no=draft.version_no,
        fields=body.fields,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    out = _out(draft)
    assert out is not None
    return out


@router.post("/case-views/{code}/publish", response_model=TemplateOut)
@trusted_service_for(BFF_INTERNAL)
async def publish(code: str, session: Session, person: Manager) -> TemplateOut:
    started = time.perf_counter()
    repo = _repo(session, person)
    # the lock first: the draft that is checked is the draft that goes live
    await repo.lock(code)
    draft = await repo.get(code, "draft")
    if draft is None:
        raise ApiError(409, "no_draft", "There is no draft to publish")
    # a field may have been reclassified since the draft was saved
    await _check(repo, draft.header_fields, [f.key for f in draft.fields])
    published = await repo.publish(code)
    await session.commit()
    assert published is not None
    log.info(
        "case_view_published",
        code=code,
        version_no=published.version_no,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    out = _out(published)
    assert out is not None
    return out
