"""Read-only queries for the Workflow Runner: onboardings, snapshot, state, inbox and event catalog.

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

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.state.models import (
    ClockState,
    DocumentState,
    OnboardingState,
    StepInstance,
)

from app.repository.documents import DocumentRepository
from app.repository.identifiers import TenantIdRepository

_RESTART_RULES = (
    "SELECT d.event_type, a.params FROM config.event_prerequisite_action a "
    "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
    "WHERE a.action_type = 'restart_step' AND a.enabled AND a.status = 'approved'"
)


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
    tenant_name: str
    tenant_code: str
    customer_type: str
    workflow_key: str
    version_no: int
    version_status: str
    tenant_uid: uuid.UUID
    owning_tenant: str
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


@dataclass(frozen=True)
class EventRow:
    uid: uuid.UUID
    event_type: str
    source_system: str
    description: str | None
    statuses: list[str] | None
    actions: list[dict[str, Any]]


_WORKFLOW = (
    "SELECT c.uid, c.opportunity_id, c.status, c.started_at, t.name, t.tenant_code, "
    "ct.customer_type_key, w.workflow_key, v.version_no, v.status, c.tenant_uid, ot.name, "
    "c.completed_at, c.trashed_at "
    "FROM runtime.onboarding_case c "
    "JOIN onboard.tenant ot ON ot.uid = c.owning_tenant_uid "
    "JOIN onboard.tenant t ON t.uid = c.tenant_uid "
    "JOIN config.customer_type ct ON ct.uid = c.customer_type_uid "
    "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
    "JOIN config.workflow w ON w.uid = v.workflow_uid "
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


class ViewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def active_workflows(
        self, limit: int = 200, *, trashed: bool = False
    ) -> list[WorkflowRow]:
        """The onboardings: the active ones first, then the finished ones (complete, cancelled).
        The ones in the trash are left out unless ``trashed`` is true."""
        where = "" if trashed else "WHERE c.trashed_at IS NULL "
        rows = await self.session.execute(
            text(
                _WORKFLOW
                + where
                + "ORDER BY (c.status = 'active') DESC, c.started_at DESC LIMIT :n"
            ),
            {"n": limit},
        )
        return [WorkflowRow(*r) for r in rows]

    async def workflow(self, case_uid: uuid.UUID) -> WorkflowRow | None:
        row = (
            await self.session.execute(text(_WORKFLOW + "WHERE c.uid = :u"), {"u": case_uid})
        ).first()
        return WorkflowRow(*row) if row else None

    async def snapshot_hash(self, case_uid: uuid.UUID) -> tuple[str, bool] | None:
        """The hash of the pinned snapshot, and whether it still matches the snapshot. None if the
        version has no snapshot (it was never published)."""
        row = (
            await self.session.execute(
                text(
                    "SELECT encode(v.snapshot_sha256, 'hex'), "
                    "v.snapshot_sha256 = sha256(convert_to(v.definition_snapshot::text, 'UTF8')) "
                    "FROM runtime.onboarding_case c "
                    "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
                    "WHERE c.uid = :u AND v.definition_snapshot IS NOT NULL"
                ),
                {"u": case_uid},
            )
        ).first()
        return (row[0], bool(row[1])) if row else None

    async def snapshot_json(self, case_uid: uuid.UUID) -> dict[str, Any]:
        raw = (
            await self.session.execute(
                text(
                    "SELECT v.definition_snapshot FROM runtime.onboarding_case c "
                    "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
                    "WHERE c.uid = :u"
                ),
                {"u": case_uid},
            )
        ).scalar_one()
        parsed = _json(raw)
        assert isinstance(parsed, dict)
        return parsed

    async def account_values(self, case_uid: uuid.UUID) -> dict[str, dict[str, Any]]:
        """What each account brings itself: account key -> data field key -> value.

        A personal data field (the address, the DEA number) shows as ``(hidden)``, like the
        values of the onboarding.
        """
        rows = await self.session.execute(
            text(
                "SELECT a.account_key, f.field_key, f.is_pii, v.value_text, v.value_numeric, "
                "v.value_date, v.value_boolean, v.value_json "
                "FROM runtime.onboarding_case_value v "
                "JOIN runtime.onboarding_case_account a ON a.uid = v.onboarding_case_account_uid "
                "JOIN config.data_field f ON f.uid = v.data_field_uid "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "ORDER BY a.account_key, f.field_key"
            ),
            {"c": case_uid},
        )
        found: dict[str, dict[str, Any]] = {}
        for key, field, pii, text_, num, day, flag, js in rows:
            value = next((x for x in (text_, num, day, flag, js) if x is not None), None)
            found.setdefault(key, {})[field] = "(hidden)" if pii else value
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
                "SELECT f.field_key, f.label, f.data_type, f.is_pii, v.value_text, "
                "v.value_numeric, v.value_date, v.value_boolean, v.value_json, v.version_no, "
                "v.source, "
                "v.validation_status FROM runtime.onboarding_case_value v "
                "JOIN config.data_field f ON f.uid = v.data_field_uid "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL ORDER BY f.field_key"
            ),
            {"c": case_uid},
        )
        values = [
            ValueRow(r[0], r[1], r[2], r[3], _typed(r[4:9]), r[9], r[10], r[11]) for r in value_rows
        ]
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
        rules = [
            (r[0], list((r[1] or {}).get("forget_events") or []))
            for r in await self.session.execute(text(_RESTART_RULES))
        ]
        events = events_that_count(arrived, rules)
        instance_rows = await self.session.execute(
            text(
                "SELECT DISTINCT ON (s.code) s.code, i.status, i.run_no "
                "FROM runtime.workflow_step_instance i "
                "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                "WHERE i.onboarding_case_uid = :c AND "
                "i.scope IN ('onboarding', 'account', 'form') "
                "ORDER BY s.code, i.run_no DESC"
            ),
            {"c": case_uid},
        )
        step_instances = {r[0]: StepInstance(r[1], r[2]) for r in instance_rows}
        case = await self.workflow(case_uid)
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
        attributes = (
            {
                "onboarding_id": str(case_uid),
                "opportunity_id": case.opportunity_id,
                "tenant_name": case.tenant_name,
                "customer_type": case.customer_type,
            }
            if case
            else {}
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
        event_rows = await self.session.execute(
            text(
                "SELECT ck.clock_key, e.effect, e.occurred_at, s.code "
                "FROM runtime.sla_clock_event e "
                "JOIN config.sla_milestone m ON m.uid = e.sla_milestone_uid "
                "JOIN config.sla_clock ck ON ck.uid = m.clock_uid "
                "LEFT JOIN runtime.workflow_step_instance i "
                "ON i.uid = e.workflow_step_instance_uid "
                "LEFT JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                "WHERE e.onboarding_case_uid = :c AND e.effect IN ('start', 'stop') "
                "ORDER BY e.occurred_at, e.created_at"
            ),
            {"c": case_uid},
        )
        clocks: dict[str, ClockState] = {}
        for key, effect, at, code in event_rows:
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
                "SELECT s.code, s.name, i.status, i.run_no, i.waiting_on, i.started_at, i.done_at "
                "FROM runtime.workflow_step_instance i "
                "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                "WHERE i.onboarding_case_uid = :c ORDER BY s.code, i.run_no"
            ),
            {"c": case_uid},
        )
        return [StepInstanceRow(r[0], r[1], r[2], r[3], list(r[4] or []), r[5], r[6]) for r in rows]

    async def outbox(self, case_uid: uuid.UUID) -> list[OutboxRow]:
        """The actions the controller has queued, and what each one is.

        Only the parts of the payload that name the action are read: a task's title, an operation,
        a template, and where it goes. Its context and inputs hold personal data and are not.
        """
        rows = await self.session.execute(
            text(
                "SELECT o.uid, s.code, o.action_type, "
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
                "LEFT JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                "LEFT JOIN runtime.task t ON t.outbox_action_uid = o.uid "
                "WHERE o.onboarding_case_uid = :c ORDER BY o.created_at, s.code, o.uid"
            ),
            {"c": case_uid},
        )
        return [OutboxRow(*r) for r in rows]

    async def outbox_list(
        self, case_uid: uuid.UUID | None, limit: int = 100
    ) -> list[OutboxListRow]:
        """The latest outbox rows, all or for one onboarding. Like ``outbox``, only the parts of
        the payload that name the action are read (never a context or an input)."""
        where = "WHERE o.onboarding_case_uid = :c " if case_uid else ""
        rows = await self.session.execute(
            text(
                "SELECT o.uid, c.opportunity_id, s.code, o.action_type, "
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
                "LEFT JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                f"{where}ORDER BY o.created_at DESC, o.uid LIMIT :n"
            ),
            {"c": case_uid, "n": limit} if case_uid else {"n": limit},
        )
        return [OutboxListRow(*r) for r in rows]

    async def inbox(self, case_uid: uuid.UUID | None, limit: int = 100) -> list[InboxRow]:
        where = "WHERE i.onboarding_case_uid = :c " if case_uid else ""
        rows = await self.session.execute(
            text(
                "SELECT i.uid, i.event_type, i.status, i.attempts, i.last_error, i.received_at, "
                "i.onboarding_case_uid, c.opportunity_id, COALESCE(i.description, d.description), "
                "CASE WHEN jsonb_typeof(i.payload->'values') = 'object' "
                "THEN ARRAY(SELECT jsonb_object_keys(i.payload->'values')) "
                "ELSE ARRAY[]::text[] END, "
                "CASE WHEN jsonb_typeof(i.payload->'identifiers') = 'object' "
                "THEN ARRAY(SELECT jsonb_object_keys(i.payload->'identifiers')) "
                "ELSE ARRAY[]::text[] END "
                "FROM runtime.event_inbox i "
                "LEFT JOIN runtime.onboarding_case c ON c.uid = i.onboarding_case_uid "
                "LEFT JOIN config.event_definition d ON d.uid = i.event_definition_uid "
                f"{where}ORDER BY i.received_at DESC LIMIT :n"
            ),
            {"c": case_uid, "n": limit} if case_uid else {"n": limit},
        )
        return [InboxRow(*r) for r in rows]

    async def document_type_names(self, keys: list[str]) -> dict[str, str]:
        rows = await self.session.execute(
            text("SELECT type_key, name FROM config.document_type WHERE type_key = ANY(:k)"),
            {"k": keys},
        )
        return {r[0]: r[1] for r in rows}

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
        definitions = await self.session.execute(
            text(
                "SELECT uid, event_type, source_system, description, statuses "
                "FROM config.event_definition ORDER BY event_type"
            )
        )
        actions = await self.session.execute(
            text(
                "SELECT event_definition_uid, position, action_type, params "
                "FROM config.event_prerequisite_action WHERE enabled "
                "AND status IN ('approved', 'published') ORDER BY event_definition_uid, position"
            )
        )
        by_event: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for uid, position, action_type, params in actions:
            by_event.setdefault(uid, []).append(
                {"position": position, "action_type": action_type, "params": _json(params)}
            )
        return [
            EventRow(r[0], r[1], r[2], r[3], list(r[4]) if r[4] else None, by_event.get(r[0], []))
            for r in definitions
        ]

    async def customer_type_keys(self) -> list[str]:
        rows = await self.session.execute(
            text("SELECT customer_type_key FROM config.customer_type ORDER BY 1")
        )
        return [r[0] for r in rows]
