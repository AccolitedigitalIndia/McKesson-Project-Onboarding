"""Builds the test screen's views from the database and ``wf_engine``. Read-only."""

from __future__ import annotations

import time
import uuid

from onboard_logging import get_logger
from wf_engine.expectations import Need
from wf_engine.rules import NoRules
from wf_engine.snapshot import SnapshotError, parse_snapshot
from wf_engine.steps import StepState, derive_steps

from app.errors import ApiError
from app.repository.view import ViewRepository
from app.testui import expected
from app.testui.schemas import (
    BlockerOut,
    DecisionOut,
    EventType,
    ExpectedEvent,
    InboxItem,
    NeedOut,
    StartOptions,
    StepInstanceOut,
    StepOut,
    UnservableNeed,
    ValueOut,
    WorkflowDetail,
    WorkflowItem,
)

log = get_logger(__name__)

HIDDEN = "(hidden)"


async def list_workflows(repo: ViewRepository) -> list[WorkflowItem]:
    return [
        WorkflowItem(
            onboarding_id=w.uid,
            opportunity_id=w.opportunity_id,
            label=f"{w.opportunity_id} ({w.customer_type}, started {w.started_at:%Y-%m-%d %H:%M})",
            status=w.status,
            started_at=w.started_at,
            customer_type=w.customer_type,
            workflow=w.workflow_key,
            version_no=w.version_no,
        )
        for w in await repo.active_workflows()
    ]


async def workflow_detail(repo: ViewRepository, case_uid: uuid.UUID) -> WorkflowDetail:
    started = time.perf_counter()
    row = await repo.workflow(case_uid)
    if row is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    pinned = await repo.snapshot_hash(case_uid)
    if pinned is None:
        raise ApiError(409, "workflow_not_published", "The onboarding's version has no snapshot")
    try:
        snapshot = parse_snapshot(await repo.snapshot_json(case_uid))
    except SnapshotError as exc:
        log.error(
            "test_ui_snapshot_invalid", onboarding_id=str(case_uid), problems=len(exc.problems)
        )
        raise ApiError(409, "snapshot_invalid", "The pinned snapshot is not valid") from exc
    loaded = await repo.state(case_uid)
    evaluation = derive_steps(snapshot, loaded.state, NoRules())
    catalog = await repo.event_catalog()

    starters = {
        e.event_type
        for e in catalog
        if any(a["action_type"] == "create_onboarding" for a in e.actions)
    }
    needs_by_step: dict[str, list[Need]] = {}
    for step in evaluation.steps:
        if step.state is StepState.IN_PROGRESS:  # what a waiting step needs comes later
            needs_by_step[step.code] = [n for b in step.blockers for n in b.needs]
    offers, unservable = expected.collect(needs_by_step, catalog, starters)

    steps = [
        StepOut(
            code=s.code,
            name=s.name,
            scope=s.scope,
            who=list(s.who),
            state=s.state.value,
            blockers=[
                BlockerOut(
                    label=b.label,
                    kind=b.kind,
                    unmet_facts=list(b.unmet_facts),
                    needs=[
                        NeedOut(kind=n.kind, key=n.key, outcomes=list(n.outcomes)) for n in b.needs
                    ],
                )
                for b in s.blockers
            ],
        )
        for s in evaluation.steps
    ]
    instances = [StepInstanceOut(**vars(i)) for i in await repo.step_instances(case_uid)]
    values = [
        ValueOut(
            field_key=v.field_key,
            label=v.label,
            value=HIDDEN if v.is_pii else _plain(v.value),
            version_no=v.version_no,
            source=v.source,
            validation_status=v.validation_status,
            hidden=v.is_pii,
        )
        for v in loaded.values
    ]
    log.info(
        "test_ui_workflow_viewed",
        onboarding_id=str(case_uid),
        steps=len(steps),
        expected_events=len(offers),
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return WorkflowDetail(
        onboarding_id=row.uid,
        opportunity_id=row.opportunity_id,
        status=row.status,
        customer_type=row.customer_type,
        workflow=row.workflow_key,
        version_no=row.version_no,
        snapshot_sha256=pinned[0],
        snapshot_ok=pinned[1],
        step_instances=instances,
        steps=steps,
        facts=evaluation.facts,
        values=values,
        decisions=[
            DecisionOut(
                kind=d.kind, outcome=d.outcome, version_no=d.version_no, decided_by=d.decided_by
            )
            for d in loaded.decisions
        ],
        events_seen=loaded.events,
        expected_events=[ExpectedEvent(**vars(o)) for o in offers],
        unservable=[UnservableNeed(step=s, need=f"{n.kind}: {n.key}") for s, n in unservable],
    )


def _plain(value: object) -> object:
    """A value the screen can show as JSON (numbers and dates as text)."""
    if value is None or isinstance(value, bool | int | str | list | dict):
        return value
    return str(value)


async def list_event_types(repo: ViewRepository) -> list[EventType]:
    return [
        EventType(
            event_type=e.event_type,
            source_system=e.source_system,
            description=e.description,
            statuses=e.statuses,
            actions=[str(a["action_type"]) for a in e.actions],
        )
        for e in await repo.event_catalog()
    ]


async def start_options(repo: ViewRepository) -> StartOptions:
    catalog = await repo.event_catalog()
    starters = [
        e.event_type
        for e in catalog
        if any(a["action_type"] == "create_onboarding" for a in e.actions)
    ]
    return StartOptions(
        event_type=starters[0] if starters else None,
        customer_types=await repo.customer_type_keys(),
    )


async def list_inbox(repo: ViewRepository, case_uid: uuid.UUID | None) -> list[InboxItem]:
    return [
        InboxItem(
            inbox_uid=i.uid,
            event_type=i.event_type,
            status=i.status,
            attempts=i.attempts,
            last_error=(i.last_error or "")[:300] or None,
            received_at=i.received_at,
            opportunity_id=i.opportunity_id,
        )
        for i in await repo.inbox(case_uid)
    ]
