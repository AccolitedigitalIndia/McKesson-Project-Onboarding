"""Builds the Workflow Test Console's views from the database and ``workflow_engine``. Read-only."""

from __future__ import annotations

import time
import uuid
from typing import Any

from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine import documents as wf_documents
from workflow_engine.expectations import Need
from workflow_engine.rules import NoRules, RuleEvaluator
from workflow_engine.snapshot import SnapshotError, parse_snapshot
from workflow_engine.steps import StepState, derive_steps

from app.config_client import current as current_catalog
from app.console import expected
from app.console.schemas import (
    AccountOut,
    ActionQueuedOut,
    BlockerOut,
    DecisionOut,
    DocumentWhyOut,
    EventType,
    ExpectedEvent,
    IdentifierOut,
    InboxItem,
    NeedOut,
    OutboxItem,
    RequiredDocumentOut,
    RuleResultOut,
    RuleSimulation,
    RuleSimulationIn,
    RuleStatementOut,
    RuleTrace,
    SalesforceIdCheck,
    ScheduledEventOut,
    StartOptions,
    StepInstanceOut,
    StepOut,
    UnservableNeed,
    ValueOut,
    WorkflowDetail,
    WorkflowItem,
    WorkflowRuleOut,
)
from app.errors import ApiError
from app.identity import UserDirectory
from app.identity import current as current_identity
from app.mocks import mock_reason, step_mocks
from app.repository.identifiers import TenantIdRepository
from app.repository.intake import SYSTEM
from app.repository.view import OutboxRow, ViewRepository
from app.rules.mock import MockRules

log = get_logger(__name__)

HIDDEN = "(hidden)"
# a step the controller has started and not finished
STARTED = ("started", "needs_attention")


async def _tenant_name(directory: UserDirectory, tenant_uid: uuid.UUID) -> str:
    """The tenant's name from the user-service (the uid itself when it does not know it)."""
    found = await directory.tenants([tenant_uid])
    return found[tenant_uid].name if tenant_uid in found else str(tenant_uid)


async def customer_name_taken(name: str, directory: UserDirectory | None = None) -> bool:
    """Whether any customer tenant has this name (case and edge spaces ignored).

    Like the Salesforce id check, a DELIBERATE exception to ADR-0008: a name in use must be
    refused before the event is sent, so only the bare "taken" leaves the tenant. There is no code
    parameter: a caller could use it to probe which codes exist. The server-side refusal of the
    start event (``routes/events.py``) knows the event's own customer and exempts it."""
    name = name.strip()
    if not name:
        return False
    return bool(await (directory or current_identity()).tenants_named(name))


async def salesforce_id_check(
    repo: ViewRepository,
    sf_id: str,
    directory: UserDirectory | None = None,
    *,
    scope: TenantScope,
) -> SalesforceIdCheck:
    """Who holds this Salesforce Account id: a customer, an account of an onboarding, or nobody.

    The caller learns that the id is taken (any kind but ``new``), and nothing else unless it may
    see an onboarding that holds it: for the others the answer is the same plain ``account``, with
    no name, opportunity or count, no hint of what holds it.

    This is a DELIBERATE exception to ADR-0008 ("another tenant's record looks absent"): an id that
    is already used must be refused before the person sends the start event, so "taken" has to be
    said. Nothing but that bare fact leaves the tenant (documented in the README)."""
    everything = scope.everything
    own = sorted(scope.tenant_uids)
    customer = (
        await repo.session.execute(
            text(
                "SELECT i.tenant_uid, count(c.uid) FILTER (WHERE :all "
                "OR c.owning_tenant_uid = ANY(CAST(:own AS uuid[]))) FROM runtime.tenant_id i "
                "LEFT JOIN runtime.onboarding_case c ON c.tenant_uid = i.tenant_uid "
                "WHERE i.id_type = 'salesforce_account' AND i.id_value = :v "
                "GROUP BY i.tenant_uid"
            ),
            {"v": sf_id, "all": everything, "own": own},
        )
    ).first()
    directory = directory or current_identity()
    if customer is not None and not everything and not int(customer[1]):
        return SalesforceIdCheck(id=sf_id, kind="account")  # taken, by nothing the caller may see
    if customer is not None:
        seen = int(customer[1])
        return SalesforceIdCheck(
            id=sf_id,
            kind="customer",
            # a customer with no onboarding yet is nobody's: only the super tenant sees its name
            name=await _tenant_name(directory, customer[0]) if everything or seen else None,
            onboardings=seen,
        )
    account = (
        await repo.session.execute(
            text(
                "SELECT a.name, c.tenant_uid, c.opportunity_id, "
                "(:all OR c.owning_tenant_uid = ANY(CAST(:own AS uuid[]))) "
                "FROM runtime.external_ref r "
                "JOIN runtime.onboarding_case c ON c.uid = r.onboarding_case_uid "
                "LEFT JOIN runtime.onboarding_case_account a "
                "ON a.uid = r.onboarding_case_account_uid "
                "WHERE r.system = 'salesforce' AND r.external_id = :v"
            ),
            {"v": sf_id, "all": everything, "own": own},
        )
    ).first()
    if account is not None and not account[3]:
        return SalesforceIdCheck(id=sf_id, kind="account")  # taken, by an onboarding not shown
    if account is not None:
        return SalesforceIdCheck(
            id=sf_id,
            kind="account",
            name=account[0] or await _tenant_name(directory, account[1]),
            opportunity_id=account[2],
            onboardings=1,
        )
    return SalesforceIdCheck(id=sf_id, kind="new")


def progress_of(o: OutboxRow) -> str:
    """What has happened to an action, in words. The delivery status alone says little: it is
    ``done`` as soon as the action is handed over, while the task it created may still be open."""
    if o.status == "cancelled":
        return "cancelled"  # the case ended, or a restarted step cancelled it, before it was sent
    if o.status == "pending":
        return "waiting to be sent"
    if o.status == "processing":
        return "being sent"
    if o.status == "failed":
        return "failed, will be tried again"
    if o.status == "dead_letter":
        return "gave up"
    if o.task_status in ("open", "in_progress"):
        if o.action_type == "call_adapter":
            return "waiting for your answer"
        return "waiting for you" if o.action_type == "invite_user" else "task open"
    if o.task_status == "done":
        return f"task done: {o.task_outcome}" if o.task_outcome else "task done"
    if o.task_status == "cancelled":
        return "task cancelled"
    if o.action_type == "call_adapter":
        return _ONBOARD_DONE.get(o.what or "") or (
            "records created" if (o.what or "").startswith("onboard.") else "system called"
        )
    return "sent"


# What S01's own operations did, for the Progress column (they call no outside system).
_ONBOARD_DONE = {
    "onboard.validate_records": "records checked: all valid",
    "onboard.init_wf": "workflow initialised",
    "onboard.start_wf": "workflow started",
}


async def _accounts(repo: ViewRepository, case_uid: uuid.UUID) -> list[AccountOut]:
    """The accounts of an onboarding, each with what the site brings itself."""
    brought = await repo.account_values(case_uid)
    return [
        AccountOut(**a, attributes=brought.get(str(a["account_key"]), {}))
        for a in await repo.accounts(case_uid)
    ]


async def list_workflows(
    repo: ViewRepository,
    directory: UserDirectory | None = None,
    *,
    trashed: bool = False,
    scope: TenantScope,
) -> list[WorkflowItem]:
    rows = await repo.active_workflows(trashed=trashed, scope=scope)
    names: dict[uuid.UUID, str] = {}
    try:  # one call for the page; the list still works without the names
        found = await (directory or current_identity()).tenants({w.tenant_uid for w in rows})
        names = {uid: t.name for uid, t in found.items()}
    except ApiError as exc:
        log.warning("workflow_names_unavailable", status_code=exc.status_code)
    return [
        WorkflowItem(
            onboarding_id=w.uid,
            opportunity_id=w.opportunity_id,
            customer_name=names.get(w.tenant_uid),
            label=f"{w.opportunity_id} ({w.customer_type}, started {w.started_at:%Y-%m-%d %H:%M})"
            + ("" if w.status == "active" else f" [{w.status}]")
            + (" [trash]" if w.trashed_at else ""),
            status=w.status,
            started_at=w.started_at,
            customer_type=w.customer_type,
            workflow=w.workflow_key,
            version_no=w.version_no,
            trashed=w.trashed_at is not None,
        )
        for w in rows
    ]


async def set_trashed(session: AsyncSession, case_uid: uuid.UUID, *, trash: bool) -> None:
    """Move a cancelled case to the trash, or back. The case and everything about it stay: only the
    list hides it. Only a cancelled case can be trashed; a case not in the trash cannot be restored.
    The caller has checked that the case exists."""
    row = (
        await session.execute(
            text(
                "SELECT status, trashed_at IS NOT NULL FROM runtime.onboarding_case WHERE uid = :c"
            ),
            {"c": case_uid},
        )
    ).one()
    if trash and row[0] != "cancelled":
        raise ApiError(409, "not_cancelled", "Only a cancelled case can be moved to the trash")
    if trash == row[1]:
        return  # already there (or already out): nothing changes
    await session.execute(
        text(
            "UPDATE runtime.onboarding_case SET trashed_at = "
            "CASE WHEN :t THEN now() END, updated_by = :sys WHERE uid = :c"
        ),
        {"t": trash, "sys": SYSTEM, "c": case_uid},
    )
    await session.commit()
    log.info("case_trashed" if trash else "case_restored", onboarding_case_uid=str(case_uid))


def _rule_results(evaluated: dict[str, Any]) -> list[RuleResultOut]:
    return [
        RuleResultOut(
            rule_id=r["rule_id"],
            name=r.get("rule_name", r["rule_id"]),
            version=r.get("rule_version"),
            status=r["status"],
            outputs=r.get("outputs", {}),
            decided_by=[
                RuleStatementOut(statement=s["statement"], text=s["text"])
                for s in r.get("decided_by", [])
            ],
            facts_not_given=r.get("facts_not_given", []),
            reason=r.get("reason"),
        )
        for r in evaluated["rules"]
    ]


async def simulate_rules(
    repo: ViewRepository,
    case_uid: uuid.UUID,
    rules: RuleEvaluator | None,
    body: RuleSimulationIn,
    scope: TenantScope,
) -> RuleSimulation:
    """The rules run on the case's facts with the ones in ``body`` replaced: which documents would
    be asked for, and why. Read only: the case, its values and its tasks are not touched."""
    from app.rules.engine import EngineRules  # local: loads nothing until the engine is on

    if not isinstance(rules, EngineRules):
        raise ApiError(409, "rule_engine_off", "Start the runner with WORKER_RULES=engine")
    if await repo.workflow(case_uid, scope) is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    case_state = (await repo.state(case_uid)).state
    state = rules.what_if(case_state, body.customer_type, dict(body.values))
    evaluated = rules.evaluate_all(state)
    return RuleSimulation(
        facts=evaluated["facts"],
        facts_dropped=evaluated["facts_dropped"],
        rules=_rule_results(evaluated),
        documents=[DocumentWhyOut(**d) for d in rules.why_documents(state)],
    )


async def rule_trace(
    repo: ViewRepository, case_uid: uuid.UUID, rules: RuleEvaluator | None, scope: TenantScope
) -> RuleTrace:
    """What the rule engine decides for this onboarding now, rule by rule, and which of the rules
    the workflow's facts name it answers. Read only: nothing is written or queued."""
    from app.rules.engine import EngineRules  # local: loads nothing until the engine is on

    if await repo.workflow(case_uid, scope) is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    try:
        snapshot = parse_snapshot(await repo.snapshot_json(case_uid))
    except SnapshotError as exc:
        raise ApiError(409, "snapshot_invalid", "The pinned snapshot is not valid") from exc
    if not isinstance(rules, EngineRules):
        return RuleTrace(
            mode="mock" if isinstance(rules, MockRules) else "off",
            pinned_rules=len(snapshot.rule_versions),
        )
    state = (await repo.state(case_uid)).state
    evaluated = rules.evaluate_all(state)
    keys = sorted({f.rule for f in snapshot.facts if f.rule})
    return RuleTrace(
        mode="engine",
        pinned_rules=len(snapshot.rule_versions),
        facts=evaluated["facts"],
        facts_dropped=evaluated["facts_dropped"],
        rules=_rule_results(evaluated),
        workflow_rules=[
            WorkflowRuleOut(
                rule_key=k, answered_by=rules.answered_by(k), satisfied=rules.satisfied(k, state)
            )
            for k in keys
        ],
    )


async def workflow_detail(
    repo: ViewRepository,
    case_uid: uuid.UUID,
    rules: RuleEvaluator | None = None,
    directory: UserDirectory | None = None,
    *,
    scope: TenantScope,
) -> WorkflowDetail:
    started = time.perf_counter()
    row = await repo.workflow(case_uid, scope)  # a case outside the scope does not exist
    if row is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    # the customer's tenant and the tenant that works the case: one call to the user-service
    names = await (directory or current_identity()).tenants([row.tenant_uid, row.owning_tenant_uid])
    tenant_code = names[row.tenant_uid].code if row.tenant_uid in names else str(row.tenant_uid)
    owning_tenant = (
        names[row.owning_tenant_uid].name
        if row.owning_tenant_uid in names
        else str(row.owning_tenant_uid)
    )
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
    # TODO(rules-engine): the same stand-in the controller uses (see workflow_engine/rules.py).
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
    # An event that only follows a decision is not offered before it: the invitation cannot be
    # sent before the contact is approved.
    decided = {(d.kind, d.outcome) for d in loaded.decisions}
    offers = [
        o
        for o in offers
        if o.event_type not in OFFERED_AFTER_DECISION
        or OFFERED_AFTER_DECISION[o.event_type] in decided
    ]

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
    instances = [
        StepInstanceOut(**vars(i), mocks=step_mocks(snapshot.step(i.code)))
        for i in await repo.step_instances(case_uid)
    ]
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
            progress=progress_of(o),
            mock=mock_reason(o.action_type, o.what),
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
        tenant_code=tenant_code,
        status=row.status,
        owning_tenant=owning_tenant,
        started_at=row.started_at,
        completed_at=row.completed_at,
        trashed_at=row.trashed_at,
        customer_type=row.customer_type,
        workflow=row.workflow_key,
        version_no=row.version_no,
        snapshot_sha256=pinned[0],
        snapshot_ok=pinned[1],
        step_instances=instances,
        actions_queued=queued,
        scheduled_events=await _scheduled(repo.session, case_uid),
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
        accounts=await _accounts(repo, case_uid),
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
    """A value of the field's type to start from in the Test Console: the person edits it."""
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

# Events the Runner offers only once a decision has been made: (kind, outcome). The invitation to
# sign in follows the approval of the contact (S21), so its event is not offered before it.
OFFERED_AFTER_DECISION = {"okta.invitation.sent": ("contact_approval", "approved")}

# S01's own operations: automatic, no person and no outside system. What each one does.
_ONBOARD_SENTENCES = {
    "onboard.create_user": "Add the contact from the request as the customer's main user",
    "onboard.create_account": (
        "Create the customer's account, and one account for each site listed in the request"
    ),
    "onboard.record_start_values": (
        "Save the details from the request: legal name, address, contact email and the rest"
    ),
    "onboard.record_start_identifiers": (
        "Save the identifier numbers from the request, such as the NPI (not yet verified)"
    ),
    "onboard.add_external_ref": (
        "Save the opportunity id and each Salesforce account id from the request"
    ),
    "onboard.init_wf": "Set up what the workflow needs in order to run",
    "onboard.start_wf": "Mark the workflow as started",
    "onboard.validate_records": (
        "Check that everything saved above is complete: contact, accounts, site ids, "
        "legal name, address, contact email and NPI"
    ),
}


async def _scheduled(session: AsyncSession, case_uid: uuid.UUID) -> list[ScheduledEventOut]:
    """The events scheduled for later: the ones still to come first, soonest first."""
    rows = await session.execute(
        text(
            "SELECT e.event_type, e.due_at, e.status, e.delivered_at, i.workflow_step_uid, "
            "e.source_kind, e.source_name "
            "FROM runtime.scheduled_event e "
            "LEFT JOIN runtime.workflow_step_instance i ON i.uid = e.workflow_step_instance_uid "
            "WHERE e.onboarding_case_uid = :c "
            "ORDER BY (e.status = 'delivered'), e.due_at, e.event_type"
        ),
        {"c": case_uid},
    )
    found = list(rows)
    steps = await current_catalog().steps({r[4] for r in found if r[4] is not None})
    return [
        ScheduledEventOut(
            event_type=r[0],
            due_at=r[1],
            status=r[2],
            delivered_at=r[3],
            scheduled_by=_scheduled_by(
                steps[r[4]].code if r[4] in steps else None,
                steps[r[4]].name if r[4] in steps else None,
                r[5],
                r[6],
            ),
        )
        for r in found
    ]


def _scheduled_by(code: str | None, name: str | None, kind: str, source: str | None) -> str:
    """Who asked for the event, from what is stamped on the row: "S01 Onboarding started: started
    the SLA clock onboarding_time", "S05 Customer access: SLA rule invitation"."""
    step = f"{code} {name}" if code else "no step"
    if kind == "sla_clock":
        return f"{step}: started the SLA clock {source}"
    if kind == "sla_rule":
        return f"{step}: SLA rule {source}"
    if kind == "task_clock":
        return f"{step}: the deadline of a task (task clock {source})"
    return f"{step}: a schedule_event action"


async def move_time(session: AsyncSession, case_uid: uuid.UUID, days: int) -> int:
    """Dev only: as if ``days`` days had passed for this onboarding's scheduled events. Every event
    still to come is pulled ``days`` closer. The caller then delivers what is due
    (``runtime.scheduled.deliver_due``): the events arrive through the event door and the controller
    responds to them. Nothing is faked in the controller. Returns how many events moved."""
    moved = (
        await session.execute(
            text(
                "UPDATE runtime.scheduled_event SET due_at = due_at - make_interval(days => :d), "
                "updated_by = :sys WHERE onboarding_case_uid = :c AND status = 'scheduled' "
                "RETURNING uid"
            ),
            {"d": days, "c": case_uid, "sys": SYSTEM},
        )
    ).all()
    await session.commit()
    return len(moved)


def describe_action(action_type: str, what: str | None, goes_to: str | None) -> str:
    """What an outbox row does, in a sentence. Only the parts of the payload that name the action
    (never a context or an input, which hold personal data)."""
    if action_type == "create_task":
        return f"Create the task '{what}' for {goes_to}"
    if action_type == "call_adapter":
        if (what or "") in _ONBOARD_SENTENCES:  # our own code, not an outside system
            return _ONBOARD_SENTENCES[what or ""]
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
    if action_type == "schedule_event":
        return f"Ask for the event {what} to arrive later"
    return f"{action_type}: {what}" if what else action_type


async def list_outbox(
    repo: ViewRepository, case_uid: uuid.UUID | None, scope: TenantScope
) -> list[OutboxItem]:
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
            mock=mock_reason(o.action_type, o.what),
            created_at=o.created_at,
            sent_at=o.sent_at,
        )
        for o in await repo.outbox_list(case_uid, scope=scope)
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


def describe_recorded(
    action: dict[str, object], values_sent: list[str], identifiers_sent: list[str]
) -> str:
    """What one prerequisite action recorded for one event, in words.

    The configuration of an event type lists everything it *may* record (``describe_prerequisite``);
    one event usually carries only part of it (a lookup records its own answer). Only the field and
    identifier names the event carried are shown, never a value.
    """
    kind = str(action["action_type"])
    params = action["params"]
    assert isinstance(params, dict)
    if kind not in ("record_values", "record_identifier"):
        return describe_prerequisite(action)
    allowed = params.get("fields") or params.get("types")
    sent = values_sent if kind == "record_values" else identifiers_sent
    recorded = [k for k in sent if not allowed or k in allowed]
    name = kind.replace("_", " ")
    if not recorded:
        return f"{name}: none in this event"
    extra = f" as {params['status']}" if params.get("status") else ""
    return f"{name}: {', '.join(recorded)}{extra}"


async def list_inbox(
    repo: ViewRepository, case_uid: uuid.UUID | None, scope: TenantScope
) -> list[InboxItem]:
    # what each event type does when it arrives is configuration (config.event_prerequisite_action);
    # what one event recorded is the part of it that the event carried
    catalog = {e.event_type: e.actions for e in await repo.event_catalog()}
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
            actions=[
                describe_recorded(a, i.values_sent, i.identifiers_sent)
                for a in catalog.get(i.event_type, [])
            ],
            steps=list(i.steps),
            action_codes=list(
                dict.fromkeys(str(a["action_type"]) for a in catalog.get(i.event_type, []))
            ),
        )
        for i in await repo.inbox(case_uid, scope=scope)
    ]
