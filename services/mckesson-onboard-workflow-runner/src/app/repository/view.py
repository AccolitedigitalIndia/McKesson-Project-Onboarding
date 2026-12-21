"""Read-only queries for the Workflow Test Console: onboardings, snapshot, state, inbox, events.

Nothing here writes. The state is read into ``workflow_engine``'s ``OnboardingState`` so the
library can say where each step stands, and into display rows for the screen. Values of fields
that are personal data are marked, so the service can hide them. No function logs a value.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.state.models import (
    ClockState,
    DocumentState,
    OnboardingState,
    StepInstance,
)

from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.identity import current as current_identity
from app.repository.documents import DocumentRepository
from app.repository.identifiers import TenantIdRepository

log = get_logger(__name__)


def _like(pattern: str) -> re.Pattern[str]:
    """An SQL LIKE pattern (``%`` any text, ``_`` one character) as a regular expression."""
    return re.compile(
        "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern)
    )


def events_that_count(
    arrived: dict[str, datetime], rules: list[tuple[str, list[str]]]
) -> list[str]:
    """The event types the controller may use as facts, sorted.

    ``arrived``: each event type of the onboarding and when its latest one came. ``rules``: for each
    restart event type, the patterns of the events it makes the step forget. An event that matches
    a pattern stops counting if no event of its type came after the latest restart event.
    """
    kept: list[str] = []
    for event_type, latest in arrived.items():
        forgotten = False
        for restart_type, patterns in rules:
            restarted_at = arrived.get(restart_type)
            if restarted_at is None or event_type == restart_type or latest >= restarted_at:
                continue
            if any(_like(p).fullmatch(event_type) for p in patterns):
                forgotten = True
                break
        if not forgotten:
            kept.append(event_type)
    return sorted(kept)


@dataclass(frozen=True)
class WorkflowRow:
    uid: uuid.UUID
    opportunity_id: str
    status: str
    started_at: datetime
    customer_type: str
    workflow_key: str
    version_no: int
    version_status: str
    tenant_uid: uuid.UUID
    # The tenants' names and codes are the user-service's: a screen that shows them asks for them
    # (``app.identity``), the evaluation does not need them.
    owning_tenant_uid: uuid.UUID
    completed_at: datetime | None
    trashed_at: datetime | None = None


@dataclass(frozen=True)
class ValueRow:
    field_key: str
    label: str
    data_type: str
    is_pii: bool
    value: Any
    version_no: int
    source: str
    validation_status: str


@dataclass(frozen=True)
class DecisionRow:
    kind: str
    outcome: str
    version_no: int
    decided_by: str


@dataclass(frozen=True)
class StepInstanceRow:
    code: str
    name: str
    status: str
    run_no: int
    waiting_on: list[str]
    started_at: datetime | None
    done_at: datetime | None


@dataclass(frozen=True)
class OutboxRow:
    uid: uuid.UUID
    step_code: str | None
    action_type: str
    what: str | None  # the task's title, the adapter operation, or the notice template
    goes_to: str | None  # the role, the adapter, or the audience
    status: str
    created_at: datetime
    error: str | None  # the exception type of the last failure
    # The task this action made, if it made one: how that task stands (open, done) and its outcome.
    task_status: str | None = None
    task_outcome: str | None = None


@dataclass(frozen=True)
class OutboxListRow:
    uid: uuid.UUID
    opportunity_id: str
    step_code: str | None
    action_type: str
    what: str | None
    goes_to: str | None
    status: str
    attempts: int
    error: str | None  # the exception type of the last failure
    created_at: datetime
    sent_at: datetime | None


@dataclass(frozen=True)
class LoadedState:
    state: OnboardingState
    values: list[ValueRow]
    decisions: list[DecisionRow]
    events: list[str]


@dataclass(frozen=True)
class InboxRow:
    uid: uuid.UUID
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    received_at: datetime
    onboarding_case_uid: uuid.UUID | None
    opportunity_id: str | None
    description: str | None
    # the names (never the values) of the data fields and identifier types the event carried
    values_sent: list[str]
    identifiers_sent: list[str]
    # the steps whose actions the controller decided on because of this event
    steps: list[str]


@dataclass(frozen=True)
class EventRow:
    uid: uuid.UUID
    event_type: str
    source_system: str
    description: str | None
    statuses: list[str] | None
    actions: list[dict[str, Any]]


# The names of the customer type and of the workflow version are the configurator-service's:
# the case row carries their uids, and ``_workflow_rows`` asks for the names in one batch each.
# Which snapshots name which looked-up attribute: (snapshot sha256, word) -> bool. Bounded.
_NAMED: dict[tuple[str, str], bool] = {}
MAX_NAMED = 256

# The attributes of the evaluation that need a call to another service. The rule, for the state, the
# task context, the notice templates and the adapters alike: such an attribute is looked up ONLY if
# the case's pinned definition names its key (a task's "Customer" line reads ``tenant_name``), so an
# evaluation of a workflow that does not read it never waits for the other service. A new one is
# added here, with its lookup in ``state()``.
TENANT_NAME = "tenant_name"
LOOKED_UP_ATTRIBUTES = (TENANT_NAME,)

_WORKFLOW = (
    "SELECT c.uid, c.opportunity_id, c.status, c.started_at, c.customer_type_uid, "
    "c.workflow_version_uid, c.tenant_uid, c.owning_tenant_uid, c.completed_at, c.trashed_at "
    "FROM runtime.onboarding_case c "
)


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _typed(row: Any) -> Any:
    """The value of a runtime value row, from whichever typed column holds it."""
    text_v, numeric_v, date_v, bool_v, json_v = row
    if text_v is not None:
        return text_v
    if numeric_v is not None:
        return Decimal(numeric_v)
    if date_v is not None:
        return date_v if isinstance(date_v, date) else date.fromisoformat(str(date_v))
    if bool_v is not None:
        return bool_v
    return _json(json_v)


def _only(scope: TenantScope, alias: str = "c") -> tuple[list[str], dict[str, Any]]:
    """The WHERE condition (and its parameter) that keeps the cases ``scope`` may see: those the
    caller's tenants own (ADR-0008, the same rule as the tasks). ``everything``: no condition. An
    empty scope is ``ANY('{}')``: nothing, never "no filter". There is no default and no ``None``:
    a caller that forgets the scope does not run (fail closed); the one reader that needs every
    case, the evaluator, uses ``workflow_unscoped`` by name."""
    if scope.everything:
        return [], {}
    return (
        [f"{alias}.owning_tenant_uid = ANY(CAST(:own AS uuid[]))"],
        {"own": sorted(scope.tenant_uids)},
    )


class ViewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def active_workflows(
        self, limit: int = 200, *, trashed: bool = False, scope: TenantScope
    ) -> list[WorkflowRow]:
        """The onboardings: the active ones first, then the finished ones (complete, cancelled).
        The ones in the trash are left out unless ``trashed`` is true. With a ``scope`` only the
        cases it may see."""
        conditions, params = _only(scope)
        if not trashed:
            conditions.append("c.trashed_at IS NULL")
        where = ("WHERE " + " AND ".join(conditions) + " ") if conditions else ""
        rows = await self.session.execute(
            text(
                _WORKFLOW
                + where
                + "ORDER BY (c.status = 'active') DESC, c.started_at DESC LIMIT :n"
            ),
            {"n": limit, **params},
        )
        return await self._workflow_rows(list(rows))

    async def visible(self, case_uid: uuid.UUID, scope: TenantScope) -> bool:
        """Whether the case exists and ``scope`` may see it (a case outside it is, to the caller,
        a case that does not exist)."""
        conditions, params = _only(scope)
        found = await self.session.execute(
            text(
                "SELECT 1 FROM runtime.onboarding_case c WHERE c.uid = :u"
                + "".join(f" AND {c}" for c in conditions)
            ),
            {"u": case_uid, **params},
        )
        return found.first() is not None

    async def _workflow_rows(self, rows: list[Any]) -> list[WorkflowRow]:
        """The case rows with the names of their customer type and workflow version."""
        if not rows:
            return []
        catalog = current_catalog()
        types = await catalog.customer_types({r[4] for r in rows})
        versions = await catalog.versions({r[5] for r in rows})
        found: list[WorkflowRow] = []
        for r in rows:
            ctype, version = types.get(r[4]), versions.get(r[5])
            found.append(
                WorkflowRow(
                    r[0], r[1], r[2], r[3],
                    ctype.key if ctype else str(r[4]),
                    version.workflow_key if version else "",
                    version.version_no if version else 0,
                    version.status if version else "",
                    r[6], r[7], r[8], r[9],
                )
            )  # fmt: skip
        return found

    async def workflow(self, case_uid: uuid.UUID, scope: TenantScope) -> WorkflowRow | None:
        """The case as ``scope`` may see it: a case outside the scope is, to the caller, absent."""
        conditions, params = _only(scope)
        return await self._one_workflow(case_uid, conditions, params)

    async def workflow_unscoped(self, case_uid: uuid.UUID) -> WorkflowRow | None:
        """The case whoever owns it. For the evaluator and the executor, which act for the system
        on a case they were handed, never for a caller's request: a route must use ``workflow``."""
        return await self._one_workflow(case_uid, [], {})

    async def _one_workflow(
        self, case_uid: uuid.UUID, conditions: list[str], params: dict[str, Any]
    ) -> WorkflowRow | None:
        row = (
            await self.session.execute(
                text(_WORKFLOW + "WHERE c.uid = :u" + "".join(f" AND {c}" for c in conditions)),
                {"u": case_uid, **params},
            )
        ).first()
        return (await self._workflow_rows([row]))[0] if row else None

    async def _version_of(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        return (
            await self.session.execute(
                text("SELECT workflow_version_uid FROM runtime.onboarding_case WHERE uid = :u"),
                {"u": case_uid},
            )
        ).scalar_one_or_none()

    async def snapshot_hash(self, case_uid: uuid.UUID) -> tuple[str, bool] | None:
        """The hash of the pinned snapshot, and whether it still matches the snapshot. None if the
        version has no snapshot (it was never published)."""
        version = await self._version_of(case_uid)
        found = await current_catalog().snapshot(version) if version else None
        return (found.sha256, found.hash_matches) if found else None

    async def _snapshot_names(self, word: str, case_uid: uuid.UUID) -> bool:
        """Whether the case's pinned definition mentions ``word`` (an attribute an action reads).

        The text of a definition is searched once for each (snapshot hash, word): a snapshot is
        immutable, so the answer is too, and ``state()`` (run for every evaluation) asks only a
        dictionary."""
        version = await self._version_of(case_uid)
        found = await current_catalog().snapshot(version) if version else None
        if found is None:
            raise ConfigUnavailable("the onboarding's workflow version has no snapshot")
        key = (found.sha256, word)
        named = _NAMED.get(key)
        if named is None:
            named = word in json.dumps(found.snapshot)
            if len(_NAMED) >= MAX_NAMED:
                _NAMED.clear()
            _NAMED[key] = named
        return named

    async def snapshot_json(self, case_uid: uuid.UUID) -> dict[str, Any]:
        """The pinned definition. A case whose version has none is an error (``ConfigUnavailable``,
        retried), never an empty definition: an empty one would decide on nothing."""
        version = await self._version_of(case_uid)
        found = await current_catalog().snapshot(version) if version else None
        if found is None:
            raise ConfigUnavailable("the onboarding's workflow version has no snapshot")
        return found.snapshot

    async def account_values(self, case_uid: uuid.UUID) -> dict[str, dict[str, Any]]:
        """What each account brings itself: account key -> data field key -> value.

        A personal data field (the address, the DEA number) shows as ``(hidden)``, like the
        values of the onboarding.
        """
        rows = await self.session.execute(
            text(
                "SELECT a.account_key, v.data_field_uid, v.value_text, v.value_numeric, "
                "v.value_date, v.value_boolean, v.value_json "
                "FROM runtime.onboarding_case_value v "
                "JOIN runtime.onboarding_case_account a ON a.uid = v.onboarding_case_account_uid "
                "WHERE v.onboarding_case_uid = :c AND v.is_current"
            ),
            {"c": case_uid},
        )
        found_rows = list(rows)
        fields = await current_catalog().data_fields_by_uid({r[1] for r in found_rows})
        lost = {r[1] for r in found_rows if r[1] not in fields}
        if lost:
            # a screen only: the account's other values still show; the loss is not silent
            log.warning(
                "account_values_unknown_fields", onboarding_case_uid=str(case_uid), count=len(lost)
            )
        ordered = sorted(
            (r for r in found_rows if r[1] in fields), key=lambda r: (r[0], fields[r[1]].key)
        )
        found: dict[str, dict[str, Any]] = {}
        for key, field_uid, text_, num, day, flag, js in ordered:
            value = next((x for x in (text_, num, day, flag, js) if x is not None), None)
            field = fields[field_uid]
            found.setdefault(key, {})[field.key] = "(hidden)" if field.is_pii else value
        return found

    async def accounts(self, case_uid: uuid.UUID) -> list[dict[str, str | None]]:
        """The accounts of an onboarding, the parent first, with the Salesforce id if kept."""
        rows = await self.session.execute(
            text(
                "SELECT a.account_key, a.name, p.account_key, r.external_id "
                "FROM runtime.onboarding_case_account a "
                "LEFT JOIN runtime.onboarding_case_account p ON p.uid = a.parent_account_uid "
                "LEFT JOIN runtime.external_ref r "
                "ON r.onboarding_case_account_uid = a.uid AND r.system = 'salesforce' "
                "WHERE a.onboarding_case_uid = :c "
                "ORDER BY (a.parent_account_uid IS NOT NULL), a.account_key"
            ),
            {"c": case_uid},
        )
        return [
            {"account_key": r[0], "name": r[1], "parent_key": r[2], "salesforce_id": r[3]}
            for r in rows
        ]

    async def state(self, case_uid: uuid.UUID) -> LoadedState:
        value_rows = await self.session.execute(
            text(
                "SELECT v.data_field_uid, v.value_text, "
                "v.value_numeric, v.value_date, v.value_boolean, v.value_json, v.version_no, "
                "v.source, v.validation_status FROM runtime.onboarding_case_value v "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL"
            ),
            {"c": case_uid},
        )
        value_list = list(value_rows)
        dictionary = await current_catalog().data_fields_by_uid({r[0] for r in value_list})
        # This state DECIDES (the controller reads it): a value whose field the configurator did
        # not return would be a fact that silently is not there, so the evaluation stops and is
        # tried again (it is the configurator that is out of step, not the event).
        unknown = {r[0] for r in value_list if r[0] not in dictionary}
        if unknown:
            log.error(
                "state_unknown_data_fields", onboarding_case_uid=str(case_uid), count=len(unknown)
            )
            raise ConfigUnavailable("the configurator does not know a data field of the onboarding")
        values = sorted(
            (
                ValueRow(
                    dictionary[r[0]].key,
                    dictionary[r[0]].label,
                    dictionary[r[0]].data_type,
                    dictionary[r[0]].is_pii,
                    _typed(r[1:6]),
                    r[6],
                    r[7],
                    r[8],
                )
                for r in value_list
            ),
            key=lambda v: v.field_key,
        )
        decision_rows = await self.session.execute(
            text(
                "SELECT kind, outcome, version_no, decided_by "
                "FROM runtime.onboarding_case_decision "
                "WHERE onboarding_case_uid = :c AND is_current "
                "AND onboarding_case_account_uid IS NULL ORDER BY kind"
            ),
            {"c": case_uid},
        )
        decisions = [DecisionRow(*r) for r in decision_rows]
        # A restart (restart_step) runs a step again, so the events of its earlier run that the
        # restart lists no longer count: its actions must wait for each other again, in order.
        arrived = {
            r[0]: r[1]
            for r in await self.session.execute(
                text(
                    "SELECT e.event_type, max(e.received_at) FROM runtime.event_inbox e "
                    "WHERE e.onboarding_case_uid = :c GROUP BY 1"
                ),
                {"c": case_uid},
            )
        }
        rules = await current_catalog().restart_rules()
        events = events_that_count(arrived, rules)
        instance_rows = list(
            await self.session.execute(
                text(
                    "SELECT i.workflow_step_uid, i.status, i.run_no "
                    "FROM runtime.workflow_step_instance i "
                    "WHERE i.onboarding_case_uid = :c AND "
                    "i.scope IN ('onboarding', 'account', 'form') "
                    "ORDER BY i.run_no DESC"
                ),
                {"c": case_uid},
            )
        )
        step_names = await current_catalog().steps({r[0] for r in instance_rows})
        step_instances: dict[str, StepInstance] = {}
        for step_uid, status, run_no in instance_rows:  # the highest run of each step first
            info = step_names.get(step_uid)
            if info is None:  # a step that ran has to be known: else the step looks never started
                log.error("state_unknown_step", onboarding_case_uid=str(case_uid))
                raise ConfigUnavailable("the configurator does not know a step of the onboarding")
            if info.code not in step_instances:
                step_instances[info.code] = StepInstance(status, run_no)
        case = await self.workflow_unscoped(case_uid)
        tenant_ids = (
            await TenantIdRepository(self.session).for_tenant(case.tenant_uid) if case else []
        )
        # only a verified identifier counts for a condition; an unverified one is not trusted, but
        # an action may still send it (it is how the registry is asked to verify it)
        identifiers: dict[str, tuple[str, ...]] = {}
        unverified: dict[str, tuple[str, ...]] = {}
        account_ids: dict[str, dict[str, tuple[str, ...]]] = {}
        for found in tenant_ids:
            if found.account_key is not None:  # a child site's own number
                if found.status == "verified":
                    mine = account_ids.setdefault(found.account_key, {})
                    mine[found.id_type] = (*mine.get(found.id_type, ()), found.id_value)
                continue
            kept = identifiers if found.status == "verified" else unverified
            kept[found.id_type] = (*kept.get(found.id_type, ()), found.id_value)
        documents = {
            d.key: DocumentState(
                signed=d.signed,
                scan_status=d.scan_status,
                validation_status=d.validation_status,
                version_no=d.version_no,
                file_name=d.file_name,
            )
            for d in await DocumentRepository(self.session).current(case_uid)
        }
        attributes: dict[str, str] = (
            {
                "onboarding_id": str(case_uid),
                "opportunity_id": case.opportunity_id,
                "customer_type": case.customer_type,
            }
            if case
            else {}
        )
        if case and await self._snapshot_names(TENANT_NAME, case_uid):
            # The customer's name is the user-service's. It is asked for only when the pinned
            # definition reads it (a task's "Customer" line), so an evaluation of a workflow that
            # does not never waits for it.
            names = await current_identity().tenants([case.tenant_uid])
            attributes[TENANT_NAME] = (
                names[case.tenant_uid].name if case.tenant_uid in names else str(case.tenant_uid)
            )
        clocks = await self._clocks(case_uid)
        state = OnboardingState(
            values={v.field_key: v.value for v in values},
            attributes=attributes,
            step_instances=step_instances,
            identifiers=identifiers,
            account_identifiers=account_ids,
            unverified_identifiers=unverified,
            documents=documents,
            value_statuses={v.field_key: v.validation_status for v in values},
            decisions={d.kind: d.outcome for d in decisions},
            decision_versions={d.kind: d.version_no for d in decisions},
            events_seen=frozenset(events),
            clocks=clocks,
            case_status=case.status if case else "active",
        )
        return LoadedState(state, values, decisions, events)

    async def _clocks(self, case_uid: uuid.UUID) -> dict[str, ClockState]:
        """The SLA clocks of the onboarding.

        A clock runs from its latest ``start`` event, and has stopped if a ``stop`` came after it.
        """
        event_rows = list(
            await self.session.execute(
                text(
                    "SELECT e.sla_milestone_uid, e.effect, e.occurred_at, i.workflow_step_uid "
                    "FROM runtime.sla_clock_event e "
                    "LEFT JOIN runtime.workflow_step_instance i "
                    "ON i.uid = e.workflow_step_instance_uid "
                    "WHERE e.onboarding_case_uid = :c AND e.effect IN ('start', 'stop') "
                    "ORDER BY e.occurred_at, e.created_at"
                ),
                {"c": case_uid},
            )
        )
        catalog = current_catalog()
        milestones = await catalog.sla_milestones_by_uid({r[0] for r in event_rows})
        steps = await catalog.steps({r[3] for r in event_rows if r[3] is not None})
        clocks: dict[str, ClockState] = {}
        for milestone_uid, effect, at, step_uid in event_rows:
            milestone = milestones.get(milestone_uid)
            if milestone is None:
                continue
            key = milestone.clock_key
            code = steps[step_uid].code if step_uid in steps else None
            now = clocks.get(key)
            if effect == "start" and (now is None or now.stopped_at is not None):
                clocks[key] = ClockState(at, None, code)
            elif effect == "stop" and now is not None and now.stopped_at is None:
                clocks[key] = ClockState(now.started_at, at, now.step_code)
        return clocks

    async def step_instances(self, case_uid: uuid.UUID) -> list[StepInstanceRow]:
        """The steps the controller has started: saved rows, not a calculation."""
        rows = await self.session.execute(
            text(
                "SELECT i.workflow_step_uid, i.status, i.run_no, i.waiting_on, i.started_at, "
                "i.done_at FROM runtime.workflow_step_instance i "
                "WHERE i.onboarding_case_uid = :c"
            ),
            {"c": case_uid},
        )
        found = list(rows)
        names = await current_catalog().steps({r[0] for r in found})
        if any(r[0] not in names for r in found):
            # a screen: the known steps still show; the loss is not silent
            log.warning("step_instances_unknown_steps", onboarding_case_uid=str(case_uid))
        made = [
            StepInstanceRow(
                names[r[0]].code, names[r[0]].name, r[1], r[2], list(r[3] or []), r[4], r[5]
            )
            for r in found
            if r[0] in names
        ]
        return sorted(made, key=lambda s: (s.code, s.run_no))

    async def outbox(self, case_uid: uuid.UUID) -> list[OutboxRow]:
        """The actions the controller has queued, and what each one is.

        Only the parts of the payload that name the action are read: a task's title, an operation,
        a template, and where it goes. Its context and inputs hold personal data and are not.
        """
        rows = await self.session.execute(
            text(
                "SELECT o.uid, i.workflow_step_uid, o.action_type, "
                "coalesce(o.payload->>'title', o.payload->>'operation', "
                "o.payload->>'template', o.payload->>'what', o.payload->>'event_type', "
                "o.payload->>'step'), "
                "coalesce(o.payload->>'role', o.payload->>'queue', "
                "split_part(o.payload->>'operation', '.', 1), "
                "o.payload->>'audience', o.payload->>'goes_to'), "
                "o.status, o.created_at, o.last_error, t.status, t.outcome "
                "FROM runtime.outbox_action o "
                "LEFT JOIN runtime.workflow_step_instance i "
                "ON i.uid = o.workflow_step_instance_uid "
                "LEFT JOIN runtime.task t ON t.outbox_action_uid = o.uid "
                "WHERE o.onboarding_case_uid = :c"
            ),
            {"c": case_uid},
        )
        found = list(rows)
        names = await current_catalog().steps({r[1] for r in found if r[1] is not None})
        made = [OutboxRow(r[0], names[r[1]].code if r[1] in names else None, *r[2:]) for r in found]
        return sorted(
            made, key=lambda o: (o.created_at, o.step_code is None, o.step_code or "", o.uid)
        )

    async def outbox_list(
        self, case_uid: uuid.UUID | None, limit: int = 100, *, scope: TenantScope
    ) -> list[OutboxListRow]:
        """The latest outbox rows, all or for one onboarding. Like ``outbox``, only the parts of
        the payload that name the action are read (never a context or an input). With a ``scope``
        only the rows of the cases it may see."""
        conditions, scoped = _only(scope)
        if case_uid:
            conditions.append("o.onboarding_case_uid = :c")
        where = ("WHERE " + " AND ".join(conditions) + " ") if conditions else ""
        rows = await self.session.execute(
            text(
                "SELECT o.uid, c.opportunity_id, i.workflow_step_uid, o.action_type, "
                "coalesce(o.payload->>'title', o.payload->>'operation', "
                "o.payload->>'template', o.payload->>'what', o.payload->>'event_type', "
                "o.payload->>'step'), "
                "coalesce(o.payload->>'role', o.payload->>'queue', "
                "split_part(o.payload->>'operation', '.', 1), "
                "o.payload->>'audience', o.payload->>'goes_to'), "
                "o.status, o.retry_count, o.last_error, o.created_at, o.sent_at "
                "FROM runtime.outbox_action o "
                "JOIN runtime.onboarding_case c ON c.uid = o.onboarding_case_uid "
                "LEFT JOIN runtime.workflow_step_instance i "
                "ON i.uid = o.workflow_step_instance_uid "
                f"{where}ORDER BY o.created_at DESC, o.uid LIMIT :n"
            ),
            {"n": limit, **scoped, **({"c": case_uid} if case_uid else {})},
        )
        found = list(rows)
        names = await current_catalog().steps({r[2] for r in found if r[2] is not None})
        return [
            OutboxListRow(r[0], r[1], names[r[2]].code if r[2] in names else None, *r[3:])
            for r in found
        ]

    async def inbox(
        self, case_uid: uuid.UUID | None, limit: int = 100, *, scope: TenantScope
    ) -> list[InboxRow]:
        """The latest events received, all or for one onboarding. With a ``scope`` only those of
        the cases it may see (an event not yet tied to a case is seen only by ``everything``)."""
        conditions, scoped = _only(scope)
        if case_uid:
            conditions.append("i.onboarding_case_uid = :c")
        where = ("WHERE " + " AND ".join(conditions) + " ") if conditions else ""
        rows = await self.session.execute(
            text(
                "SELECT i.uid, i.event_type, i.status, i.attempts, i.last_error, i.received_at, "
                "i.onboarding_case_uid, c.opportunity_id, i.description, i.event_definition_uid, "
                "CASE WHEN jsonb_typeof(i.payload->'values') = 'object' "
                "THEN ARRAY(SELECT jsonb_object_keys(i.payload->'values')) "
                "ELSE ARRAY[]::text[] END, "
                "CASE WHEN jsonb_typeof(i.payload->'identifiers') = 'object' "
                "THEN ARRAY(SELECT jsonb_object_keys(i.payload->'identifiers')) "
                "ELSE ARRAY[]::text[] END, "
                "ARRAY(SELECT DISTINCT a->>'step' FROM runtime.evaluation_log e, "
                "jsonb_array_elements(CASE WHEN jsonb_typeof(e.actions) = 'array' "
                "THEN e.actions ELSE '[]'::jsonb END) a "
                "WHERE e.event_inbox_uid = i.uid AND a->>'step' IS NOT NULL ORDER BY 1) "
                "FROM runtime.event_inbox i "
                "LEFT JOIN runtime.onboarding_case c ON c.uid = i.onboarding_case_uid "
                f"{where}ORDER BY i.received_at DESC LIMIT :n"
            ),
            {"n": limit, **scoped, **({"c": case_uid} if case_uid else {})},
        )
        found = list(rows)
        described: dict[uuid.UUID, str | None] = {}
        if any(r[8] is None and r[9] is not None for r in found):
            # an event that came without a description of its own shows the catalogue's
            described = {d.uid: d.description for d in await current_catalog().event_definitions()}
        return [
            InboxRow(
                r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7],
                r[8] if r[8] is not None else described.get(r[9]),
                list(r[10]), list(r[11]), list(r[12]),
            )
            for r in found
        ]  # fmt: skip

    async def document_type_names(self, keys: list[str]) -> dict[str, str]:
        return await current_catalog().document_type_names(keys)

    async def fired_events(self, case_uid: uuid.UUID) -> set[tuple[str, str | None]]:
        """(event type, status) of the events this onboarding has already received."""
        rows = await self.session.execute(
            text(
                "SELECT DISTINCT event_type, payload->>'status' FROM runtime.event_inbox "
                "WHERE onboarding_case_uid = :c AND status IN ('new', 'processed')"
            ),
            {"c": case_uid},
        )
        return {(r[0], r[1]) for r in rows}

    async def event_catalog(self) -> list[EventRow]:
        """Every event type, with the prerequisite actions that are configured for it."""
        return [
            EventRow(
                d.uid,
                d.event_type,
                d.source_system,
                d.description,
                d.statuses,
                [
                    {"position": a.position, "action_type": a.action_type, "params": a.params}
                    for a in d.actions
                ],
            )
            for d in await current_catalog().event_definitions()
        ]

    async def customer_type_keys(self) -> list[str]:
        return await current_catalog().customer_type_keys()
