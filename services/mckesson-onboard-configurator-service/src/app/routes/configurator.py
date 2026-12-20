"""The Configurator: the admin API for the workflow definition (the ``config`` schema).

Everything is under ``/configurator``. A published version never changes: an author makes a
**draft** (a copy of the newest version), edits steps, dependencies, actions and facts, validates,
a second person approves, and publish builds the snapshot and makes the version current. Only a
draft can be edited; the database refuses anything else and this API says so (409).

``GET    /configurator/workflows``                    workflows and their versions
``GET    /configurator/versions/{id}``                one version, with all its content
``POST   /configurator/workflows/{key}/draft``        the open draft, or a new copy
``PATCH  /configurator/steps/{id}`` ``/dependencies/{id}`` ``/actions/{id}`` ``/facts/{id}``
``PATCH  /configurator/milestones/{id}``             a handoff milestone: label, order, its fact
``POST   /configurator/versions/{id}/milestones``  add a milestone (a new function key: a function)
``DELETE /configurator/milestones/{id}``            remove a milestone
``GET    /configurator/steps/{id}/sla-rules``         the SLA rules of a step (reminder, expiry)
``PUT    /configurator/steps/{id}/sla-rules/{name}``  make or replace a rule (it becomes actions)
``DELETE /configurator/steps/{id}/sla-rules/{name}``  remove a rule
``GET    /configurator/step2-settings``               the Step 2 timers, link lifetime and sender
``GET    /configurator/step2-settings/history``       who changed them, with the old values
``PUT    /configurator/step2-settings/timers``        reach-out and lock-out times, into the draft
``PUT    /configurator/step2-settings/link-lifetime`` the activation link lifetime (hours)
``PUT    /configurator/step2-settings/sender``        the sender the invitation email shows
``GET    /configurator/steps/{id}/task-clocks``       the task clocks of a step
``PUT    /configurator/steps/{id}/task-clocks/{name}``  make or replace a clock on one task
``DELETE /configurator/steps/{id}/task-clocks/{name}``  remove a clock
``GET    /configurator/task-types``                   the task types and their assignment SLAs
``PUT    /configurator/task-types/{code}``            make or replace a task type (live at once)
``POST   /configurator/versions/{id}/validate``       the draft as the controller will read it
``POST   /configurator/versions/{id}/approve``        draft -> approved (a second person)
``POST   /configurator/versions/{id}/publish``        approved -> published, current

Only the staff BFF calls these routes, for a person who holds ``configurator.access`` (asked of the
user-service on every call). That one permission covers read, edit, approve and publish (the current
product rule); what keeps one person from doing all of it is the two-person rule: the database
refuses an approval by the author of the draft, and the route refuses one by anyone who changed
anything in it (409 ``approver_is_author`` / ``approver_is_editor``). A call with no person is the
system user, allowed only with ENVIRONMENT=local and only for reads and edits: approve and publish
need a person (403 ``person_required``). An edit takes its version's row FOR SHARE, an approval or
a publish takes it FOR UPDATE, so the two never overlap; a call that wants a row lock another call
holds waits at most 5 seconds (409 ``draft_busy``). Nothing here logs an expression or a value,
only ids and the names of the fields changed.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Path
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine import step2_settings as step2
from workflow_engine import task_clocks
from workflow_engine.snapshot import SnapshotError, parse_snapshot
from workflow_engine.snapshot.conditions import shape_problems

from app import sla_rules
from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, needs_person
from app.errors import ApiError
from app.permissions import CONFIGURATOR
from app.repository.configurator import EDITABLE, ConfiguratorRepository, is_lock_timeout
from app.task_types import SLA_DEPARTMENTS, TaskType, TaskTypeRepository

log = get_logger(__name__)
# The definition is shared by every tenant, so the permission is the gate for every route here, and
# an edit, an approval or a publish is recorded as the person who made it (``X-Actor-Uid``).
who = needs_any(*CONFIGURATOR)
router = APIRouter(prefix="/configurator", tags=["configurator"], dependencies=[Depends(who)])
Session = Annotated[AsyncSession, Depends(get_session)]
Who = Annotated[Actor | None, Depends(who)]


def repo_of(session: AsyncSession, actor: Actor | None) -> ConfiguratorRepository:
    """The repository that records ``actor`` as the author (and approver). The local Runner has no
    person: it keeps the seeded author and approver, so its approval is by a second person."""
    if actor is None or actor.uid is None:
        return ConfiguratorRepository(session)
    return ConfiguratorRepository(session, author=str(actor.uid), approver=str(actor.uid))


KEY = r"^[a-z0-9_]+$"


class DocumentNeed(BaseModel):
    """A document a step needs: one document type, or the types a rule says (never both, never
    neither): the shape ``parse_snapshot`` reads, so a draft cannot hold anything else."""

    model_config = ConfigDict(extra="forbid")

    type: str | None = Field(default=None, pattern=KEY, max_length=60)
    from_rule: str | None = Field(default=None, pattern=KEY, max_length=60)

    @model_validator(mode="after")
    def _one_of(self) -> DocumentNeed:
        if (self.type is None) == (self.from_rule is None):
            raise ValueError("each entry names a type or a rule, not both, not neither")
        return self


class StepPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    # who the step is for: a few audience words such as "customer" or "internal"
    who: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=60)]] | None = Field(
        default=None, min_length=1, max_length=20
    )
    done_when: dict[str, Any] | None = None
    enabled: bool | None = None
    group_label: str | None = Field(default=None, max_length=200)
    position: int | None = Field(default=None, ge=1)
    description: str | None = Field(default=None, max_length=4000)
    # the documents the step needs: [{"type": "w_9"}, {"from_rule": "required_documents"}]
    documents: list[DocumentNeed] | None = Field(default=None, max_length=50)


class DependencyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=300)
    condition: dict[str, Any] | None = None
    is_material: bool | None = None
    position: int | None = Field(default=None, ge=1)


class ActionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fires_when: str | None = Field(default=None, pattern="^(on_start|on_done)$")
    position: int | None = Field(default=None, ge=1)
    params: dict[str, Any] | None = None


class FactPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=300)
    expression: dict[str, Any] | None = None
    description: str | None = Field(default=None, max_length=4000)


class MilestonePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=200)
    function_label: str | None = Field(default=None, min_length=1, max_length=200)
    position: int | None = Field(default=None, ge=1)
    fact_key: str | None = Field(default=None, pattern="^[a-z0-9_]+$")


class MilestoneNew(BaseModel):
    model_config = ConfigDict(extra="forbid")

    function_key: str = Field(pattern="^[a-z0-9_]+$", max_length=60)
    function_label: str = Field(min_length=1, max_length=200)
    # for a new function: where it goes among the functions (last, when left out)
    function_position: int | None = Field(default=None, ge=1)
    position: int = Field(ge=1)
    milestone_key: str = Field(pattern="^[a-z0-9_]+$", max_length=60)
    label: str = Field(min_length=1, max_length=200)
    fact_key: str = Field(pattern="^[a-z0-9_]+$")


class Draft(BaseModel):
    """The editable draft. ``status`` is always ``draft``: a version already in review or approved
    is not editable, so asking for a draft then is a 409 ``draft_in_review``, never this answer."""

    version_id: uuid.UUID
    version_no: int
    created: bool
    status: str = "draft"


class Validation(BaseModel):
    valid: bool
    problems: list[str]


class Changed(BaseModel):
    id: uuid.UUID
    changed: list[str]


class Moved(BaseModel):
    version_id: uuid.UUID
    status: str


# ------------------------------------------------------------------ read
@router.get("/workflows")
@trusted_service_for(BFF_INTERNAL)
async def workflows(session: Session, actor: Who) -> list[dict[str, Any]]:
    return await repo_of(session, actor).workflows()


@router.get("/versions/{version_id}")
@trusted_service_for(BFF_INTERNAL)
async def version(version_id: uuid.UUID, session: Session, actor: Who) -> dict[str, Any]:
    found = await repo_of(session, actor).version(version_id)
    if found is None:
        raise ApiError(404, "version_not_found", "No such workflow version")
    return found


# ------------------------------------------------------------------ draft
@router.post("/workflows/{workflow_key}/draft", response_model=Draft)
@trusted_service_for(BFF_INTERNAL)
async def make_draft(workflow_key: str, session: Session, actor: Who) -> Draft:
    """The open draft of the workflow, or a new one cloned from its newest version. The workflow's
    row is locked first: two calls at once get the same draft, not a clash on the version number."""
    return await _open_draft(repo_of(session, actor), session, workflow_key)


async def _open_draft(
    repo: ConfiguratorRepository, session: AsyncSession, workflow_key: str
) -> Draft:
    started = time.perf_counter()
    try:
        locked = await repo.lock_workflow(workflow_key)
    except DBAPIError as exc:
        await session.rollback()
        if not is_lock_timeout(exc):
            raise
        log.warning("configurator_draft_busy", workflow_key=workflow_key)
        raise ApiError(
            409, "draft_busy", "Another call is changing this workflow: try again in a moment"
        ) from None
    if not locked:
        await session.rollback()
        raise ApiError(404, "workflow_not_found", "No such workflow")
    open_draft = await repo.draft_for(workflow_key)
    if open_draft is not None:
        found = await repo.version(open_draft)
        assert found is not None
        await session.rollback()  # nothing written: let go of the workflow's row lock at once
        if found["status"] != "draft":
            raise ApiError(
                409,
                "draft_in_review",
                f"Version {open_draft} ({found['version_no']}) is {found['status']}: it cannot be "
                "edited, and no new draft can be made until it is published",
            )
        return Draft(
            version_id=open_draft,
            version_no=found["version_no"],
            created=False,
            status=found["status"],
        )
    latest = await repo.latest_version(workflow_key)
    if latest is None:
        await session.rollback()
        raise ApiError(404, "workflow_not_found", "No such workflow")
    workflow_uid, source, number = latest
    try:
        new = await repo.clone_version(source, workflow_uid, number + 1)
        await session.commit()
    except DBAPIError as exc:
        await session.rollback()
        if not is_lock_timeout(exc):
            raise
        log.warning("configurator_draft_busy", workflow_key=workflow_key)
        raise ApiError(
            409, "draft_busy", "Another call is changing this workflow: try again in a moment"
        ) from None
    log.info(
        "configurator_draft_created",
        workflow_key=workflow_key,
        version_uid=str(new),
        version_no=number + 1,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Draft(version_id=new, version_no=number + 1, created=True)


@asynccontextmanager
async def busy_guard(session: AsyncSession) -> AsyncIterator[None]:
    """A call that waited more than ``LOCK_TIMEOUT`` for a row lock (the version's or a row of the
    draft: another edit, an approval or a publish holds it) is answered 409 ``draft_busy``, not 500.
    A refusal (an ``ApiError``) lets go of the locks taken so far at once, before it is raised."""
    try:
        yield
    except ApiError:
        await session.rollback()
        raise
    except DBAPIError as exc:
        if not is_lock_timeout(exc):
            raise
        await session.rollback()
        log.warning("configurator_draft_busy", reason="row_locked")
        raise ApiError(
            409, "draft_busy", "Another call is changing this draft: try again in a moment"
        ) from None


# ------------------------------------------------------------------ edit
def _check_expressions(changes: dict[str, Any]) -> None:
    for column in ("done_when", "condition", "expression"):
        if column in changes:
            problems = shape_problems(changes[column])
            if problems:
                raise ApiError(422, "expression_not_valid", f"{column}: {problems[0]}")


async def _edit(
    session: AsyncSession, table: str, uid: uuid.UUID, body: BaseModel, actor: Actor | None
) -> Changed:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "nothing_to_change", "Send at least one field to change")
    assert set(changes) <= set(EDITABLE[table])
    _check_expressions(changes)
    started = time.perf_counter()
    repo = repo_of(session, actor)
    try:
        async with busy_guard(session):
            status = await repo.row_version_status(table, uid)
            if status is None:
                raise ApiError(404, "not_found", "No such row")
            if status != "draft":
                raise ApiError(409, "not_a_draft", "Only a draft version can be changed")
            await repo.update(table, uid, changes)
            await session.commit()
    except IntegrityError:
        await session.rollback()
        log.warning("configurator_edit_refused", table=table, row_uid=str(uid), reason="constraint")
        raise ApiError(409, "edit_refused", "The database refused this change") from None
    except DataError:
        await session.rollback()
        log.warning("configurator_edit_refused", table=table, row_uid=str(uid), reason="bad_value")
        raise ApiError(422, "value_not_valid", "A value is not valid for its column") from None
    log.info(
        "configurator_changed",
        table=table,
        row_uid=str(uid),
        fields=sorted(changes),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=uid, changed=sorted(changes))


@router.patch("/steps/{step_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def patch_step(step_id: uuid.UUID, body: StepPatch, session: Session, actor: Who) -> Changed:
    return await _edit(session, "workflow_step", step_id, body, actor)


@router.patch("/dependencies/{dependency_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def patch_dependency(
    dependency_id: uuid.UUID, body: DependencyPatch, session: Session, actor: Who
) -> Changed:
    return await _edit(session, "dependency", dependency_id, body, actor)


@router.patch("/actions/{action_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def patch_action(
    action_id: uuid.UUID, body: ActionPatch, session: Session, actor: Who
) -> Changed:
    if body.params is not None:
        await _check_timer_edit(repo_of(session, actor), action_id, body.params)
    return await _edit(session, "workflow_step_action", action_id, body, actor)


async def _check_timer_edit(
    repo: ConfiguratorRepository, action_id: uuid.UUID, params: dict[str, Any]
) -> None:
    """A timer must be a length of time above zero, and a Step 2 timer must fit the other Step 2
    values (the reach-out time earlier than the lock-out time and the link lifetime). The generic
    editor gets the same answer as the Step 2 settings."""
    event = params.get("event")
    if event is None:
        return  # not a schedule_event param set (it names the event it schedules): not a timer
    try:
        step2.check_one_timer(params)
    except step2.TimerProblem as exc:
        log.warning("step2_setting_refused", setting="timer", action_uid=str(action_id))
        raise ApiError(422, "step2_setting_not_valid", str(exc)) from None
    if event not in step2.TIMER_EVENTS.values():
        return
    version = await repo.action_version(action_id)
    if version is None:
        return
    timers = {name: after for name, (_, after) in (await repo.step2_timers(version)).items()}
    name = next(n for n, e in step2.TIMER_EVENTS.items() if e == event)
    timers[name] = str(params.get("after", timers.get(name, "")))
    if set(timers) == set(step2.TIMER_EVENTS):
        await _need_allowed(repo, timers["reach_out"], timers["lock_out"], None)


async def _lifetime(repo: ConfiguratorRepository) -> tuple[int, bool]:
    """(the link lifetime in hours, whether it is the built-in default)."""
    saved = await repo.parameter(step2.LINK_LIFETIME_KEY)
    if saved is None:
        return step2.DEFAULT_LINK_LIFETIME_HOURS, True
    try:
        return int(saved["value"]), False
    except ValueError:  # a bad row must not stop the screen
        return step2.DEFAULT_LINK_LIFETIME_HOURS, True


async def _need_allowed(
    repo: ConfiguratorRepository, reach_out: str, lock_out: str, lifetime_hours: int | None
) -> None:
    """Raise a 422 with the reason when the values are not allowed together."""
    hours = lifetime_hours if lifetime_hours is not None else (await _lifetime(repo))[0]
    try:
        step2.check(reach_out, lock_out, hours)
    except step2.TimerProblem as exc:
        log.warning("step2_setting_refused", setting="timers")
        raise ApiError(422, "step2_setting_not_valid", str(exc)) from None


@router.patch("/facts/{fact_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def patch_fact(fact_id: uuid.UUID, body: FactPatch, session: Session, actor: Who) -> Changed:
    return await _edit(session, "fact_definition", fact_id, body, actor)


# ------------------------------------------------------------------ handoff milestones
async def _draft_milestone(repo: ConfiguratorRepository, milestone_id: uuid.UUID) -> uuid.UUID:
    """The version of the milestone, which must be a draft."""
    found = await repo.milestone_context(milestone_id, lock=True)
    if found is None:
        raise ApiError(404, "milestone_not_found", "No such milestone")
    if found[1] != "draft":
        raise ApiError(409, "not_a_draft", "Only a draft version can be changed")
    return found[0]


async def _need_fact(repo: ConfiguratorRepository, version: uuid.UUID, fact_key: str) -> None:
    if not await repo.fact_exists(version, fact_key):
        raise ApiError(422, "fact_not_found", f"This version has no fact {fact_key}")


@router.patch("/milestones/{milestone_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def patch_milestone(
    milestone_id: uuid.UUID, body: MilestonePatch, session: Session, actor: Who
) -> Changed:
    started = time.perf_counter()
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "nothing_to_change", "Send at least one field to change")
    repo = repo_of(session, actor)
    try:
        async with busy_guard(session):
            version_uid = await _draft_milestone(repo, milestone_id)
            if "fact_key" in changes:
                await _need_fact(repo, version_uid, changes["fact_key"])
            await repo.update("milestone", milestone_id, changes)
            await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ApiError(
            409, "milestone_position_taken", "Another milestone of the function has that position"
        ) from None
    log.info(
        "configurator_changed",
        table="milestone",
        row_uid=str(milestone_id),
        fields=sorted(changes),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=milestone_id, changed=sorted(changes))


@router.post("/versions/{version_id}/milestones", response_model=Changed, status_code=201)
@trusted_service_for(BFF_INTERNAL)
async def add_milestone(
    version_id: uuid.UUID, body: MilestoneNew, session: Session, actor: Who
) -> Changed:
    started = time.perf_counter()
    repo = repo_of(session, actor)
    try:
        async with busy_guard(session):
            status = await repo.status(version_id)
            if status is None:
                raise ApiError(404, "version_not_found", "No such workflow version")
            if status != "draft":
                raise ApiError(409, "not_a_draft", "Only a draft version can be changed")
            await _need_fact(repo, version_id, body.fact_key)
            uid = await repo.add_milestone(version_id, body.model_dump())
            await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ApiError(
            409, "milestone_exists", "The function already has that milestone or that position"
        ) from None
    log.info(
        "configurator_milestone_added",
        version_uid=str(version_id),
        row_uid=str(uid),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=uid, changed=["created"])


@router.delete("/milestones/{milestone_id}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def delete_milestone(milestone_id: uuid.UUID, session: Session, actor: Who) -> Changed:
    started = time.perf_counter()
    repo = repo_of(session, actor)
    try:
        async with busy_guard(session):
            await _draft_milestone(repo, milestone_id)
            await repo.delete_milestone(milestone_id)
            await session.commit()
    except IntegrityError:
        await session.rollback()
        log.warning(
            "configurator_milestone_delete_refused", row_uid=str(milestone_id), reason="constraint"
        )
        raise ApiError(
            409, "milestone_in_use", "Something in the draft still points at this milestone"
        ) from None
    log.info(
        "configurator_milestone_deleted",
        row_uid=str(milestone_id),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=milestone_id, changed=["deleted"])


# ------------------------------------------------------------------ SLA rules
async def _draft_step(repo: ConfiguratorRepository, step_id: uuid.UUID) -> str:
    """The code of the step, which must be in a draft version."""
    found = await repo.step_context(step_id, lock=True)
    if found is None:
        raise ApiError(404, "step_not_found", "No such step")
    if found[1] != "draft":
        raise ApiError(409, "not_a_draft", "Only a draft version can be changed")
    return found[0]


@router.get("/steps/{step_id}/sla-rules")
@trusted_service_for(BFF_INTERNAL)
async def get_sla_rules(
    step_id: uuid.UUID, session: Session, actor: Who
) -> dict[str, dict[str, Any]]:
    repo = repo_of(session, actor)
    if await repo.step_context(step_id) is None:
        raise ApiError(404, "step_not_found", "No such step")
    return await repo.sla_rules(step_id)


@router.put("/steps/{step_id}/sla-rules/{name}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def put_sla_rule(
    step_id: uuid.UUID,
    name: Annotated[str, Path(pattern=sla_rules.NAME)],
    body: sla_rules.SlaRule,
    session: Session,
    actor: Who,
) -> Changed:
    """Make or replace the rule. It becomes actions of the step (and the event types it needs are
    registered), so the controller needs no change; publish makes it live."""
    started = time.perf_counter()
    repo = repo_of(session, actor)
    async with busy_guard(session):
        code = await _draft_step(repo, step_id)
        problems = await repo.sla_rule_problems(body)
        if problems:
            raise ApiError(422, "sla_rule_not_valid", problems[0])
        await repo.put_sla_rule(step_id, code, name, body)
        await session.commit()
    log.info(
        "configurator_sla_rule_saved",
        step_uid=str(step_id),
        rule=name,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=step_id, changed=[name])


@router.delete("/steps/{step_id}/sla-rules/{name}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def delete_sla_rule(
    step_id: uuid.UUID,
    name: Annotated[str, Path(pattern=sla_rules.NAME)],
    session: Session,
    actor: Who,
) -> Changed:
    started = time.perf_counter()
    repo = repo_of(session, actor)
    async with busy_guard(session):
        await _draft_step(repo, step_id)
        if not await repo.delete_sla_rule(step_id, name):
            raise ApiError(404, "sla_rule_not_found", "The step has no such SLA rule")
        await session.commit()
    log.info(
        "configurator_sla_rule_deleted",
        step_uid=str(step_id),
        rule=name,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Changed(id=step_id, changed=[name])


# ------------------------------------------------------------------ Step 2 settings
class Step2Draft(BaseModel):
    version_id: uuid.UUID
    version_no: int
    created: bool
    reach_out_after: str
    lock_out_after: str


async def _timer_values(repo: ConfiguratorRepository, version: uuid.UUID) -> dict[str, str] | None:
    timers = await repo.step2_timers(version)
    if set(timers) != set(step2.TIMER_EVENTS):
        return None
    return {
        "reach_out_after": timers["reach_out"][1],
        "lock_out_after": timers["lock_out"][1],
    }


@router.get("/step2-settings")
@trusted_service_for(BFF_INTERNAL)
async def get_step2_settings(session: Session, actor: Who) -> dict[str, Any]:
    """The Step 2 settings as they are now: the timers of the current published version (and of
    the open draft, when there is one), the link lifetime and the sender."""
    repo = repo_of(session, actor)
    current = await repo.current_version(step2.WORKFLOW_KEY)
    live = None
    if current is not None:
        live = {"version_no": current[1], **(await _timer_values(repo, current[0]) or {})}
    draft = None
    open_uid = await repo.draft_for(step2.WORKFLOW_KEY)
    if open_uid is not None:
        found = await repo.version(open_uid)
        if found is not None:
            draft = {
                "version_id": open_uid,
                "version_no": found["version_no"],
                "status": found["status"],
                **(await _timer_values(repo, open_uid) or {}),
            }
    hours, hours_default = await _lifetime(repo)
    sender = await repo.parameter(step2.SENDER_KEY)
    return {
        "workflow_key": step2.WORKFLOW_KEY,
        "current": live,
        "draft": draft,
        "link_lifetime_hours": hours,
        "link_lifetime_is_default": hours_default,
        "sender": sender["value"] if sender else step2.DEFAULT_SENDER,
        "sender_is_default": sender is None,
    }


@router.get("/step2-settings/history")
@trusted_service_for(BFF_INTERNAL)
async def step2_settings_history(session: Session, actor: Who) -> list[dict[str, Any]]:
    """The newest changes to these settings, each with the old and the new value."""
    return await repo_of(session, actor).step2_history()


@router.put("/step2-settings/timers", response_model=Step2Draft)
@trusted_service_for(BFF_INTERNAL)
async def put_step2_timers(body: step2.TimersBody, session: Session, actor: Who) -> Step2Draft:
    """Set the reach-out and lock-out times in the open draft (one is made when there is none).
    Nothing is live until the draft is approved and published, and the version the onboardings
    already running started on keeps its times; a new onboarding gets the new ones."""
    repo = repo_of(session, actor)
    await _need_allowed(repo, body.reach_out_after, body.lock_out_after, None)
    open_uid = await repo.draft_for(step2.WORKFLOW_KEY)
    if open_uid is not None and await repo.status(open_uid) != "draft":
        raise ApiError(
            409, "version_not_editable", "The open version is already approved: publish it first"
        )
    draft = await _open_draft(repo, session, step2.WORKFLOW_KEY)
    timers = await repo.step2_timers(draft.version_id)
    if set(timers) != set(step2.TIMER_EVENTS):
        raise ApiError(422, "step2_timers_not_found", "This workflow has no Step 2 timers")
    await repo.set_timer(timers["reach_out"][0], body.reach_out_after.strip())
    await repo.set_timer(timers["lock_out"][0], body.lock_out_after.strip())
    await session.commit()
    log.info("step2_timers_changed", version_uid=str(draft.version_id), version_no=draft.version_no)
    return Step2Draft(
        **draft.model_dump(),
        reach_out_after=body.reach_out_after.strip(),
        lock_out_after=body.lock_out_after.strip(),
    )


async def _save_parameter(
    session: AsyncSession,
    repo: ConfiguratorRepository,
    key: str,
    value: str,
    unit: str | None,
    reason: str | None,
) -> dict[str, str]:
    await repo.set_parameter(key, value, unit, reason)
    await session.commit()
    log.info("step2_setting_changed", setting=key)
    return {"setting": key, "value": value}


@router.put("/step2-settings/link-lifetime")
@trusted_service_for(BFF_INTERNAL)
async def put_link_lifetime(body: step2.ValueBody, session: Session, actor: Who) -> dict[str, str]:
    """How long the activation link stays valid, in hours. It has to be longer than the reach-out
    time of the current version and of the open draft."""
    repo = repo_of(session, actor)
    try:
        hours = step2.link_lifetime_hours(body.value)
    except step2.TimerProblem as exc:
        log.warning("step2_setting_refused", setting=step2.LINK_LIFETIME_KEY)
        raise ApiError(422, "step2_setting_not_valid", str(exc)) from None
    versions = [await repo.draft_for(step2.WORKFLOW_KEY)]
    current = await repo.current_version(step2.WORKFLOW_KEY)
    versions.append(current[0] if current else None)
    for version in versions:
        values = await _timer_values(repo, version) if version else None
        if values:
            await _need_allowed(repo, values["reach_out_after"], values["lock_out_after"], hours)
    return await _save_parameter(
        session, repo, step2.LINK_LIFETIME_KEY, str(hours), "hours", body.reason
    )


@router.put("/step2-settings/sender")
@trusted_service_for(BFF_INTERNAL)
async def put_sender(body: step2.ValueBody, session: Session, actor: Who) -> dict[str, str]:
    """The sender the invitation email shows (Okta sends it; this is the value kept and shown)."""
    repo = repo_of(session, actor)
    try:
        value = step2.sender(body.value)
    except step2.TimerProblem as exc:
        log.warning("step2_setting_refused", setting=step2.SENDER_KEY)
        raise ApiError(422, "step2_setting_not_valid", str(exc)) from None
    return await _save_parameter(session, repo, step2.SENDER_KEY, value, "text", body.reason)


@router.get("/steps/{step_id}/task-clocks")
@trusted_service_for(BFF_INTERNAL)
async def get_task_clocks(
    step_id: uuid.UUID, session: Session, actor: Who
) -> dict[str, dict[str, Any]]:
    repo = repo_of(session, actor)
    if await repo.step_context(step_id) is None:
        raise ApiError(404, "step_not_found", "No such step")
    return await repo.task_clocks(step_id)


@router.put("/steps/{step_id}/task-clocks/{name}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def put_task_clock(
    step_id: uuid.UUID,
    name: Annotated[str, Path(pattern=task_clocks.NAME)],
    body: task_clocks.TaskClock,
    session: Session,
    actor: Who,
) -> Changed:
    """Put a deadline on one task of the step, and say what happens when it runs out (a task for
    the team lead who can cancel the case, by default; the answers and a further deadline are
    configurable). It becomes actions of the step, so the controller needs no change; publish makes
    it live."""
    repo = repo_of(session, actor)
    code = await _draft_step(repo, step_id)
    problems = await repo.task_clock_problems(step_id, body, name)
    if problems:
        raise ApiError(422, "task_clock_not_valid", problems[0])
    await repo.put_task_clock(step_id, code, name, body)
    await session.commit()
    log.info("configurator_task_clock_saved", step_uid=str(step_id), clock=name)
    return Changed(id=step_id, changed=[name])


@router.delete("/steps/{step_id}/task-clocks/{name}", response_model=Changed)
@trusted_service_for(BFF_INTERNAL)
async def delete_task_clock(
    step_id: uuid.UUID,
    name: Annotated[str, Path(pattern=task_clocks.NAME)],
    session: Session,
    actor: Who,
) -> Changed:
    repo = repo_of(session, actor)
    await _draft_step(repo, step_id)
    if not await repo.delete_task_clock(step_id, name):
        raise ApiError(404, "task_clock_not_found", "The step has no such task clock")
    await session.commit()
    log.info("configurator_task_clock_deleted", step_uid=str(step_id), clock=name)
    return Changed(id=step_id, changed=[name])


# ------------------------------------------------------------------ validate, approve, publish
async def _problems(repo: ConfiguratorRepository, version_id: uuid.UUID) -> list[str]:
    """What the controller would refuse in this version's snapshot (empty: it is usable)."""
    snapshot = await repo.snapshot(version_id)
    try:
        parse_snapshot(snapshot)
    except SnapshotError as exc:
        return exc.problems
    return step2.snapshot_problems(snapshot, (await _lifetime(repo))[0])


async def _known(repo: ConfiguratorRepository, version_id: uuid.UUID, *, lock: bool = True) -> str:
    status = await repo.status(version_id, lock=lock)
    if status is None:
        raise ApiError(404, "version_not_found", "No such workflow version")
    return status


@router.post("/versions/{version_id}/validate", response_model=Validation)
@trusted_service_for(BFF_INTERNAL)
async def validate(version_id: uuid.UUID, session: Session, actor: Who) -> Validation:
    repo = repo_of(session, actor)
    # a read that only reports: no lock (a validate must not wait behind an edit, nor hold one)
    async with busy_guard(session):
        await _known(repo, version_id, lock=False)
        problems = await _problems(repo, version_id)
    return Validation(valid=not problems, problems=problems)


@router.post("/versions/{version_id}/approve", response_model=Moved)
@trusted_service_for(BFF_INTERNAL)
async def approve(version_id: uuid.UUID, session: Session, actor: Who) -> Moved:
    started = time.perf_counter()
    person = needs_person(actor)
    repo = repo_of(session, person)
    assert person.uid is not None  # needs_person
    approver = str(person.uid)
    try:
        async with busy_guard(session):
            # the version's row is locked first (FOR UPDATE): no edit (they take it FOR SHARE) can
            # land between the editor check below and the status change
            if await _known(repo, version_id) != "draft":
                raise ApiError(409, "not_a_draft", "Only a draft can be approved")
            problems = await _problems(repo, version_id)
            if problems:
                raise ApiError(422, "version_not_valid", f"The draft is not valid: {problems[0]}")
            # Two people: the one who approves made no change in the draft. The database refuses
            # the draft's creator; the editors are checked here (a person could edit everything
            # and approve).
            if await repo.creator_of(version_id) == approver:
                log.warning("configurator_approval_refused", reason="approver_is_author")
                raise ApiError(
                    409,
                    "approver_is_author",
                    "A draft must be approved by someone other than its author",
                )
            if await repo.has_edited(version_id, approver):
                log.warning("configurator_approval_refused", reason="approver_is_editor")
                raise ApiError(
                    409,
                    "approver_is_editor",
                    "A draft must be approved by someone who made no change in it",
                )
            if not await repo.approve(version_id):
                await session.rollback()
                raise ApiError(409, "not_a_draft", "Only a draft can be approved")
            await session.commit()
    except IntegrityError:
        # the database refuses an approval by the person who made the draft (two people)
        await session.rollback()
        log.warning("configurator_approval_refused", reason="approver_is_author")
        raise ApiError(
            409, "approver_is_author", "A draft must be approved by someone other than its author"
        ) from None
    log.info(
        "configurator_approved",
        version_uid=str(version_id),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Moved(version_id=version_id, status="approved")


@router.post("/versions/{version_id}/publish", response_model=Moved)
@trusted_service_for(BFF_INTERNAL)
async def publish(version_id: uuid.UUID, session: Session, actor: Who) -> Moved:
    started = time.perf_counter()
    person = needs_person(actor)
    repo = repo_of(session, person)
    async with busy_guard(session):
        if await _known(repo, version_id) != "approved":
            raise ApiError(409, "not_approved", "Only an approved version can be published")
        snapshot = await repo.snapshot(version_id)
        try:
            parse_snapshot(snapshot)
        except SnapshotError as exc:
            raise ApiError(422, "version_not_valid", f"Not valid: {exc.problems[0]}") from None
        step2_found = step2.snapshot_problems(snapshot, (await _lifetime(repo))[0])
        if step2_found:
            raise ApiError(422, "version_not_valid", f"Not valid: {step2_found[0]}")
        if not await repo.publish(version_id, snapshot):
            await session.rollback()
            raise ApiError(409, "not_approved", "Only an approved version can be published")
        await session.commit()
    log.info(
        "configurator_published",
        version_uid=str(version_id),
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return Moved(version_id=version_id, status="published")


# ---------------------------------------------------------------------------------- task types
class TaskTypeIn(BaseModel):
    """A task type: found by the department and title of a new task. ``assign_within_minutes``
    is how long it may wait for an assignee before the team lead is alerted, then every
    ``repeat_every_minutes``. Working time when ``business_hours_only``."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    department: str
    match_title: str | None = Field(default=None, max_length=200)
    assign_within_minutes: int = Field(gt=0, le=60 * 24 * 30)
    repeat_every_minutes: int = Field(gt=0, le=60 * 24 * 30)
    business_hours_only: bool = True
    enabled: bool = True


class TaskTypeOut(TaskTypeIn):
    code: str


@router.get("/task-types", response_model=list[TaskTypeOut])
@trusted_service_for(BFF_INTERNAL)
async def list_task_types(session: Session, actor: Who) -> list[TaskTypeOut]:
    return [TaskTypeOut(**t.as_dict()) for t in await TaskTypeRepository(session).all()]


@router.put("/task-types/{code}", response_model=TaskTypeOut)
@trusted_service_for(BFF_INTERNAL)
async def put_task_type(
    code: Annotated[str, Path(pattern=r"^[a-z0-9_]+$", max_length=60)],
    body: TaskTypeIn,
    session: Session,
    actor: Who,
) -> TaskTypeOut:
    """Make or replace a task type. Not versioned: tasks created from now on, and the alerts of
    open tasks, use it at once."""
    if body.department not in SLA_DEPARTMENTS:
        raise ApiError(422, "department_invalid", "Not a department that assigns tasks")
    author = actor.uid if actor is not None and actor.uid is not None else None
    repo = TaskTypeRepository(session, author) if author else TaskTypeRepository(session)
    created = await repo.put(TaskType(code=code, **body.model_dump()))
    await session.commit()
    log.info(
        "task_type_saved",
        code=code,
        department=body.department,
        created=created,
        assign_within_minutes=body.assign_within_minutes,
        enabled=body.enabled,
    )
    return TaskTypeOut(code=code, **body.model_dump())
