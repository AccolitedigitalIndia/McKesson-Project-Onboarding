"""Builds the Workflow Runner's views from the database and ``wf_engine``. Read-only."""

from __future__ import annotations

import time
import uuid

from onboard_logging import get_logger
from wf_engine import documents as wf_documents
from wf_engine.expectations import Need
from wf_engine.rules import NoRules, RuleEvaluator
from wf_engine.snapshot import SnapshotError, parse_snapshot
from wf_engine.steps import StepState, derive_steps

from app.errors import ApiError
from app.repository.identifiers import TenantIdRepository
from app.repository.view import ViewRepository
from app.testui import expected
from app.testui.schemas import (
    AccountOut,
    ActionQueuedOut,
    BlockerOut,
    DecisionOut,
    EventType,
    ExpectedEvent,
    IdentifierOut,
    InboxItem,
    NeedOut,
    OutboxItem,
    RequiredDocumentOut,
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
# a step the controller has started and not finished
STARTED = ("started", "needs_attention")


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


async def workflow_detail(
    repo: ViewRepository, case_uid: uuid.UUID, rules: RuleEvaluator | None = None
) -> WorkflowDetail:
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
    # TODO(rules-engine): the same stand-in the controller uses (see wf_engine/rules.py).
    rules = rules or NoRules()
    evaluation = derive_steps(snapshot, loaded.state, rules)
    catalog = await repo.event_catalog()

    starters = {
        e.event_type
        for e in catalog
        if any(a["action_type"] == "create_onboarding" for a in e.actions)
    }
    # Only the steps the controller has really started: what a step that has not started waits
    # for is not asked of anyone yet, and a calculation of what could run is not shown.
    needs_by_step: dict[str, list[Need]] = {}
    for step in evaluation.steps:
        saved = loaded.state.step_instances.get(step.code)
        if step.state is StepState.IN_PROGRESS and saved and saved.status in STARTED:
            needs_by_step[step.code] = [n for b in step.blockers for n in b.needs]
    offers, unservable = expected.collect(needs_by_step, catalog, starters)
    # An event this onboarding already received is not offered again.
    fired = await repo.fired_events(case_uid)
    offers = [o for o in offers if (o.event_type, o.status) not in fired]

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
    queued = [
        ActionQueuedOut(
            action_id=o.uid,
            description=describe_action(o.action_type, o.what, o.goes_to),
            error=o.error,
            step=o.step_code,
            action_type=o.action_type,
            what=o.what,
            goes_to=o.goes_to,
            status=o.status,
            created_at=o.created_at,
        )
        for o in await repo.outbox(case_uid)
    ]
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
        tenant_code=row.tenant_code,
        status=row.status,
        customer_type=row.customer_type,
        workflow=row.workflow_key,
        version_no=row.version_no,
        snapshot_sha256=pinned[0],
        snapshot_ok=pinned[1],
        step_instances=instances,
        actions_queued=queued,
        identifiers=[
            IdentifierOut(
                id_type=i.id_type,
                id_value=i.id_value,
                source=i.source,
                status=i.status,
                applies_to=i.account_key or "the customer",
            )
            for i in await TenantIdRepository(repo.session).for_tenant(row.tenant_uid)
        ],
        accounts=[AccountOut(**a) for a in await repo.accounts(case_uid)],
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
        expected_events=[
            ExpectedEvent(
                event_type=o.event_type,
                status=o.status,
                description=o.description,
                sends_values=o.sends_values,
                sends_identifiers=o.sends_identifiers,
                for_steps=o.for_steps,
                for_needs=o.for_needs,
                values_template={f: _sample(snapshot.field_type(f)) for f in o.value_fields},
                identifiers_template={t: _sample_identifier(t) for t in o.identifier_types},
            )
            for o in offers
        ],
        unservable=[UnservableNeed(step=s, need=f"{n.kind}: {n.key}") for s, n in unservable],
        required_documents=[
            RequiredDocumentOut(
                key=k,
                name=snapshot.document_names.get(k, k),
                status=where,
                needed_by=steps,
            )
            for k, (where, steps) in wf_documents.stages(
                snapshot,
                loaded.state,
                rules,
                [c for c, i in loaded.state.step_instances.items() if i.status in STARTED],
            ).items()
        ],
    )


def _sample(data_type: str | None) -> object:
    """A value of the field's type to start from in the Workflow Runner: the person edits it."""
    return {
        "text": "text",
        "numeric": 0,
        "boolean": True,
        "json": {},
        "identifier": "ID-0001",
        "code": "code",
        "date": "2026-01-01",
    }.get(data_type or "", "")


def _sample_identifier(id_type: str) -> str:
    return "HIN-TEST-0001" if id_type == "hin" else "ID-0001"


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


_SYSTEMS = {"lexisnexis": "LexisNexis", "hibcc": "HIBCC", "npi": "NPI registry"}


def describe_action(action_type: str, what: str | None, goes_to: str | None) -> str:
    """What an outbox row does, in a sentence. Only the parts of the payload that name the action
    (never a context or an input, which hold personal data)."""
    if action_type == "create_task":
        return f"Create the task '{what}' in the {goes_to} queue"
    if action_type == "call_adapter":
        system, _, operation = (what or "").partition(".")
        return f"Ask {_SYSTEMS.get(system, system)} to {operation.replace('_', ' ')}"
    if action_type == "send_notice":
        return f"Send the notice {what} to the {(goes_to or '').replace('_', ' ')}"
    if action_type == "invite_user":
        return "Invite the primary contact to sign in"
    if action_type == "create_credit_application":
        return "Create the credit application in Salesforce"
    if action_type == "send_credit_package":
        return "Build the credit package and send it to the credit team"
    return f"{action_type}: {what}" if what else action_type


async def list_outbox(repo: ViewRepository, case_uid: uuid.UUID | None) -> list[OutboxItem]:
    return [
        OutboxItem(
            action_id=o.uid,
            description=describe_action(o.action_type, o.what, o.goes_to),
            opportunity_id=o.opportunity_id,
            step=o.step_code,
            action_type=o.action_type,
            what=o.what,
            goes_to=o.goes_to,
            status=o.status,
            attempts=o.attempts,
            error=o.error,
            created_at=o.created_at,
            sent_at=o.sent_at,
        )
        for o in await repo.outbox_list(case_uid)
    ]


def describe_prerequisite(action: dict[str, object]) -> str:
    """One prerequisite action of an event type, in words (only what the configuration names)."""
    kind = str(action["action_type"])
    params = action["params"]
    assert isinstance(params, dict)
    name = kind.replace("_", " ")
    if kind == "record_decision":
        outcome = params.get("outcome") or f"({params.get('outcome_from', 'status')})"
        return f"{name}: {params.get('kind')} = {outcome}"
    if kind in ("record_values", "record_identifier"):
        keys = params.get("fields") or params.get("types")
        detail = ", ".join(keys) if keys else "any"
        extra = f" as {params['status']}" if params.get("status") else ""
        return f"{name}: {detail}{extra}"
    return name


async def list_inbox(repo: ViewRepository, case_uid: uuid.UUID | None) -> list[InboxItem]:
    # what each event type does when it arrives is configuration (config.event_prerequisite_action)
    by_type = {
        e.event_type: [describe_prerequisite(a) for a in e.actions]
        for e in await repo.event_catalog()
    }
    return [
        InboxItem(
            inbox_uid=i.uid,
            event_type=i.event_type,
            status=i.status,
            attempts=i.attempts,
            last_error=(i.last_error or "")[:300] or None,
            received_at=i.received_at,
            opportunity_id=i.opportunity_id,
            description=i.description,
            actions=by_type.get(i.event_type, []),
        )
        for i in await repo.inbox(case_uid)
    ]
