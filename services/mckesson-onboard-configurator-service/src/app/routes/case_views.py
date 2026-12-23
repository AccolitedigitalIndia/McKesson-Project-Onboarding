"""The department case view templates an administrator edits (the runner builds the view of a case
from the published one: ``GET /case-view-templates``).

``GET  /case-views``                  the templates and their published version
``GET  /case-views/{code}``           published, draft, roles, fields on offer
``PUT  /case-views/{code}/draft``     save the draft (name, header fields, data fields in order)
``POST /case-views/{code}/publish``   the draft becomes the published version (no second approval)

The routes need ``roles.manage`` (the administrator), asked of the user-service on every call. A
field that is personal data, or classified ``confidential``/``restricted``, is refused with 422 on
save and on publish. Each save and each publish is written to ``config.config_change_log`` and
logged (ids and field keys only).
"""

from __future__ import annotations

import time
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.case_views import HEADER_FIELDS, CaseViewRepository, TemplateRow
from app.constants import SYSTEM
from app.db import get_session
from app.deps import Actor, needs_any
from app.errors import ApiError

log = get_logger(__name__)
CASE_VIEW_MANAGE = ("roles.manage",)  # the administrator
router = APIRouter(tags=["case-views"])
Session = Annotated[AsyncSession, Depends(get_session)]
Manager = Annotated[Actor | None, Depends(needs_any(*CASE_VIEW_MANAGE))]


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


async def _exists(repo: CaseViewRepository, code: str) -> bool:
    if await repo.get(code, "published") is not None:
        return True
    return await repo.get(code, "draft") is not None


@router.put("/case-views/{code}/draft", response_model=TemplateOut)
@trusted_service_for(BFF_INTERNAL)
async def save_draft(code: str, body: DraftIn, session: Session, person: Manager) -> TemplateOut:
    started = time.perf_counter()
    repo = _repo(session, person)
    # An unknown code is refused before any lock is taken (the lock is keyed on the client's
    # code); then the lock, as publish does (the repository takes it again: same transaction),
    # and the check again under the lock.
    if not await _exists(repo, code):
        raise ApiError(404, "case_view_not_found", "No such case view")
    await repo.lock(code)
    if not await _exists(repo, code):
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
