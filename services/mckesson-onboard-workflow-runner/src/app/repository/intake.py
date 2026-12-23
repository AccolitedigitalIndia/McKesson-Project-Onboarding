"""The SQL of the event listener: definitions and prerequisite actions, the inbox, the case.

Every runtime row is written by the system user (created_by is NOT NULL). No function here logs a
value: the callers log ids and counts only.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from mckesson_db.access import owner_qualifying_tenants
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SYSTEM_USER_UID
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels import INBOX_CHANNEL
from app.config_client import current as current_catalog
from app.errors import ApiError
from app.identity import IdentityUnavailable, UserDirectory
from app.identity import current as current_identity

log = get_logger(__name__)

SYSTEM = str(SYSTEM_USER_UID)
# How long a second start event for the same opportunity waits for the first (see lock_opportunity)
OPPORTUNITY_LOCK_WAIT_MS = 10_000


def contact_link_refused(**fields: Any) -> ApiError:
    """The one refusal of a person's event that would add an existing contact to a customer (409
    ``contact_exists_elsewhere``), logged as ``contact_link_refused`` with ids only. The message
    names neither the contact nor any other tenant. It does tell the caller that the address has an
    account: a deliberate exception to ADR-0008 (like ``salesforce_id_check``), because the Start
    tab of limited-scope staff cannot work without that answer."""
    log.warning("contact_link_refused", **fields)
    return ApiError(
        409,
        "contact_exists_elsewhere",
        "This contact already has an account: only a system event may add it to a customer",
    )


# The step that invites the customer's primary contact and waits for the sign-in: the one place
# that names it. A bounced invitation only matters to a case whose instance of this step is started.
INVITATION_STEP_CODE = "S02"
# TODO: phase 1 has one internal tenant that works every case, Provider Solutions. Take the owner
# from a rule (the customer type, a queue) once another internal group takes cases (ADR-0008).
OWNING_TENANT_UID = PROVIDER_SOLUTIONS_TENANT_UID
OWNING_TENANT = str(OWNING_TENANT_UID)

# Who posted an event: "system" (Salesforce, the executor's own re-run, a schedule), "super_tenant"
# (a person who sees every tenant) or "scoped_person" (a signed-in person whose scope is LIMITED,
# forwarded by a BFF). A typed value, so a misspelt kind cannot silently count as a system caller.
CallerKind = Literal["system", "super_tenant", "scoped_person"]

# A case that is not closed: the ones whose owner matters (cancelled and complete are history).
_OPEN_CASE = "status IN ('active', 'on_hold', 'postponed')"


# The most checks of one pass that may fail in a row, and the most time one pass may take, before it
# stops asking: with the user-service slow or down, N pairs would cost N times the client timeout
# (and retries) and hold up the inbox bridge's loop for all of it. The pairs not asked are asked
# again on the next pass.
OWNER_CHECK_MAX_CONSECUTIVE_FAILURES = 3
OWNER_CHECK_BUDGET_SECONDS = 20.0


async def _qualifies(identity: UserDirectory, owner: uuid.UUID, tenant: uuid.UUID) -> bool:
    """Whether ``owner`` may own a case of ``tenant``: staff of that tenant, or of the McKesson
    tenant (whose Team Leads pick owners from both). Stops at the first yes."""
    for candidate in sorted(owner_qualifying_tenants(tenant), key=lambda t: t != tenant):
        if await identity.is_staff_of_tenant(owner, candidate):
            return True
    return False


async def unqualified_pairs(
    identity: UserDirectory,
    pairs: Sequence[tuple[uuid.UUID, uuid.UUID]],
    *,
    max_consecutive_failures: int = OWNER_CHECK_MAX_CONSECUTIVE_FAILURES,
    budget_seconds: float = OWNER_CHECK_BUDGET_SECONDS,
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """The (owner, tenant) pairs whose owner may no longer own a case of that tenant: the
    user-service's staff check, the rule ``assign_owner`` applies, so a case is never given to
    someone it would at once be taken from. A pair the user-service cannot answer for is kept
    (no answer is never "no longer qualifies") and a lone failure does not stop the rest. After
    ``max_consecutive_failures`` failures in a row (the service is down) or ``budget_seconds`` of
    checking, the pass stops: the remaining pairs are kept too and asked again on the next pass.
    One summary warning per call counts the pairs left unanswered."""
    lost: list[tuple[uuid.UUID, uuid.UUID]] = []
    answered = 0
    failures_in_a_row = 0
    stopped = ""
    began = time.monotonic()
    for owner, tenant in pairs:
        if failures_in_a_row >= max_consecutive_failures:
            stopped = "service_down"
            break
        if time.monotonic() - began >= budget_seconds:
            stopped = "budget_spent"
            break
        try:
            if not await _qualifies(identity, owner, tenant):
                lost.append((owner, tenant))
            answered += 1
            failures_in_a_row = 0
        except IdentityUnavailable:
            failures_in_a_row += 1
    if answered < len(pairs):
        log.warning(
            "owner_checks_failed",
            unanswered=len(pairs) - answered,
            checked=len(pairs),
            stopped=stopped or "none",
        )
    return lost


@dataclass(frozen=True)
class Definition:
    uid: uuid.UUID
    event_type: str
    source_system: str
    statuses: list[str] | None
    description: str | None = None
    dedupe_rule: dict[str, Any] | None = None  # what makes a duplicate; None: the sender's key


@dataclass(frozen=True)
class ConfiguredAction:
    """One row of config.event_prerequisite_action: what to do before the event is passed on.

    Only the row. The class that does the work is built from it by the ActionFactory.
    """

    position: int
    action_type: str
    params: dict[str, Any]


@dataclass(frozen=True)
class CaseRef:
    """An onboarding and the tenant it belongs to. Every runtime row carries both."""

    uid: uuid.UUID
    tenant_uid: uuid.UUID


@dataclass(frozen=True)
class ReleasedCase:
    """An open case whose owner lost access: it has no owner now, so it is the Team Lead's."""

    case_uid: uuid.UUID
    former_owner_uid: uuid.UUID
    tenant_uid: uuid.UUID  # the internal tenant that works the case (``owning_tenant_uid``)


@dataclass(frozen=True)
class DataField:
    uid: uuid.UUID
    data_type: str


# data_type of a field -> the column of onboarding_case_value that holds it
VALUE_COLUMN = {
    "text": "value_text",
    "code": "value_text",
    "identifier": "value_text",
    "numeric": "value_numeric",
    "date": "value_date",
    "boolean": "value_boolean",
    "json": "value_json",
}


def coerce(data_type: str, value: Any) -> tuple[str, Any] | None:
    """The (column, value) to store for a value of a field, or None if it does not fit its type.

    Strict on purpose: a number sent as text, or a flag sent as a number, is not guessed at.
    """
    if value is None:
        return None
    column = VALUE_COLUMN.get(data_type)
    if column is None:
        return None
    if column == "value_text":
        if isinstance(value, bool) or not isinstance(value, str | int):
            return None
        return column, str(value)
    if column == "value_numeric":
        if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
            return None
        return column, Decimal(str(value))
    if column == "value_boolean":
        return (column, value) if isinstance(value, bool) else None
    if column == "value_date":
        if not isinstance(value, str):
            return None
        try:
            return column, date.fromisoformat(value)
        except ValueError:
            return None
    return column, json.dumps(value)  # json: anything that came from JSON


class IntakeRepository:
    def __init__(self, session: AsyncSession, identity: UserDirectory | None = None) -> None:
        self.session = session
        self._identity = identity

    @property
    def identity(self) -> UserDirectory:
        """Who makes the customer tenant and its contact: the user-service (``app.identity``)."""
        return self._identity if self._identity is not None else current_identity()

    # ------------------------------------------------------------------ config
    # The definition of the workflow and the catalogues are the configurator-service's
    # (``app.config_client``): the runner reads no ``config.*`` table.
    async def definition(self, event_type: str) -> Definition | None:
        found = await current_catalog().event_definition(event_type)
        if found is None:
            return None
        return Definition(
            found.uid,
            found.event_type,
            found.source_system,
            found.statuses,
            found.description,
            found.dedupe_rule,
        )

    async def prerequisite_actions(self, definition_uid: uuid.UUID) -> list[ConfiguredAction]:
        """What to do before passing this event on, in order. Only enabled, approved rows count
        (the configurator-service answers only those): ``enabled`` is the kill switch, and a draft
        is not run."""
        found = await current_catalog().event_definition_by_uid(definition_uid)
        if found is None:
            return []
        return [ConfiguredAction(a.position, a.action_type, a.params) for a in found.actions]

    async def data_fields(self, keys: list[str]) -> dict[str, DataField]:
        if not keys:
            return {}
        found = await current_catalog().data_fields_by_key(keys)
        return {key: DataField(f.uid, f.data_type) for key, f in found.items()}

    async def _version_of(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        """The workflow version the onboarding is pinned to."""
        return (
            await self.session.execute(
                text("SELECT workflow_version_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case_uid},
            )
        ).scalar_one_or_none()

    # ------------------------------------------------------------------ inbox
    async def insert_inbox(
        self,
        definition: Definition,
        dedupe_key: str,
        external_system: str,
        external_id: str,
        envelope: dict[str, Any],
        description: str | None = None,
    ) -> uuid.UUID | None:
        """Add the event, or None if this dedupe key was already accepted."""
        return (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.event_inbox (created_by, updated_by, dedupe_key, "
                    "event_type, event_definition_uid, source, external_system, external_id, "
                    "status, payload, description) VALUES (:sys, :sys, :dk, :et, :def, :src, "
                    ":xs, :xi, 'new', CAST(:p AS jsonb), :desc) "
                    "ON CONFLICT (dedupe_key) DO NOTHING RETURNING uid"
                ),
                {
                    "sys": SYSTEM,
                    "dk": dedupe_key,
                    "et": definition.event_type,
                    "def": definition.uid,
                    "src": definition.source_system,
                    "xs": external_system,
                    "xi": external_id,
                    "p": json.dumps(envelope, default=str),
                    "desc": description or definition.description,
                },
            )
        ).scalar_one_or_none()

    async def existing_inbox(
        self, dedupe_key: str
    ) -> tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None]:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, onboarding_case_uid, tenant_uid FROM runtime.event_inbox "
                    "WHERE dedupe_key = :d"
                ),
                {"d": dedupe_key},
            )
        ).one()
        return row[0], row[1], row[2]

    async def link_parked_events(
        self, case: CaseRef, system: str, ident: str, *, except_uid: uuid.UUID
    ) -> int:
        """Give the case to the events that came before the event that created it: the ``new``
        inbox rows with no case and the same subject (``external_system``, ``external_id``). The
        database wants the case and the tenant together. Returns how many were linked; they are
        read, in the order they were received, with the rest of the case's events."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.event_inbox SET onboarding_case_uid = :c, tenant_uid = :t, "
                "updated_by = :sys WHERE status = 'new' AND onboarding_case_uid IS NULL "
                "AND external_system = :s AND external_id = :i AND uid <> :u"
            ),
            {
                "c": case.uid,
                "t": case.tenant_uid,
                "sys": SYSTEM,
                "s": system,
                "i": ident,
                "u": except_uid,
            },
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def count_keys(self, base_key: str) -> int:
        """How many events were stored under this key or its ``#n`` corrections."""
        return int(
            (
                await self.session.execute(
                    text(
                        "SELECT count(*) FROM runtime.event_inbox "
                        "WHERE dedupe_key = :k OR starts_with(dedupe_key, :p)"
                    ),
                    {"k": base_key, "p": f"{base_key}#"},
                )
            ).scalar_one()
        )

    async def non_public_value_keys(self, keys: list[str]) -> list[str]:
        """The data field keys that may not be part of a duplicate key: unknown ones and personal
        data (``is_pii``)."""
        found = await current_catalog().data_fields_by_key(keys)
        return sorted(k for k in keys if k not in found or found[k].is_pii)

    async def attach_case(self, inbox_uid: uuid.UUID, case: CaseRef) -> None:
        """Tie the event to its onboarding and tenant (the database wants both or neither)."""
        await self.session.execute(
            text(
                "UPDATE runtime.event_inbox SET onboarding_case_uid = :c, tenant_uid = :t, "
                "updated_by = :sys WHERE uid = :i"
            ),
            {"c": case.uid, "t": case.tenant_uid, "i": inbox_uid, "sys": SYSTEM},
        )

    async def is_cancelled_timer(
        self, dedupe_key: str, event_type: str, case_uid: uuid.UUID
    ) -> bool:
        """The key names a scheduled event of THIS onboarding that was cancelled (its step finished
        or restarted). Such a timer still arrives (the runner does not cancel the Service Bus
        message: that needs its sequence number kept on the row, which is not built); it is
        answered and not stored, or it would count as an event of the new run. The case is part
        of the question: another onboarding's cancelled timer, or an outside event that happens
        to reuse its key and type, is not this."""
        result = await self.session.execute(
            text(
                "SELECT 1 FROM runtime.scheduled_event "
                "WHERE dedupe_key = :k AND event_type = :t AND onboarding_case_uid = :c "
                "AND status = 'cancelled'"
            ),
            {"k": dedupe_key, "t": event_type, "c": case_uid},
        )
        return result.first() is not None

    async def timer_is_recorded(
        self, dedupe_key: str, event_type: str, case_uid: uuid.UUID
    ) -> bool:
        """A ``scheduled_event`` row with this key, event type and case exists, whatever its status
        (a delivered or cancelled one is answered by ``accept_event``). A key nobody scheduled, or
        one of another case or event type, is not a timer the runner can deliver."""
        result = await self.session.execute(
            text(
                "SELECT 1 FROM runtime.scheduled_event WHERE dedupe_key = :k "
                "AND event_type = :t AND onboarding_case_uid = :c"
            ),
            {"k": dedupe_key, "t": event_type, "c": case_uid},
        )
        return result.first() is not None

    async def mark_scheduled_delivered(
        self, dedupe_key: str, case_uid: uuid.UUID | None, event_type: str
    ) -> bool:
        """A scheduled event whose key arrived through the door (a Service Bus message carried
        it) is delivered. Only a row still ``scheduled`` for this case and event type changes: a
        cancelled one stays cancelled, a key with no row (an event nobody scheduled) or another
        case's key changes nothing."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event SET status = 'delivered', delivered_at = now(), "
                "updated_by = :sys WHERE dedupe_key = :k AND status = 'scheduled' "
                "AND onboarding_case_uid = :c AND event_type = :t RETURNING uid"
            ),
            {"k": dedupe_key, "sys": SYSTEM, "c": case_uid, "t": event_type},
        )
        return result.first() is not None

    async def cases_awaiting_invitation(
        self, tenant_uids: Sequence[uuid.UUID], occurred_at: datetime | None = None
    ) -> list[uuid.UUID]:
        """The cases that wait on a primary contact's invitation: one of the tenants the contact
        belongs to (the user-service says which, and that the person is the primary contact), where
        the invitation step is started (so the customer has not signed in: that ends the step). A
        held case counts (its events wait for the resume); a cancelled or finished one does not. A
        bounce is about an address, so every such case is affected. Nothing records which
        invitation went to which case: this is the inference. ``occurred_at``, when given, drops a
        case whose current run of the step began after the bounce (a late hook for an address that
        has been corrected since)."""
        if not tenant_uids:
            return []
        found = await self.session.execute(
            text(
                "SELECT c.uid, i.workflow_step_uid FROM runtime.onboarding_case c "
                "JOIN runtime.workflow_step_instance i ON i.onboarding_case_uid = c.uid "
                "WHERE c.tenant_uid = ANY(CAST(:t AS uuid[])) "
                "AND c.status IN ('active', 'on_hold') "
                "AND i.status = 'started' "
                "AND (CAST(:at AS timestamptz) IS NULL "
                "OR i.started_at <= CAST(:at AS timestamptz)) "
                "ORDER BY c.uid"
            ),
            {"t": list(tenant_uids), "at": occurred_at},
        )
        rows = found.all()
        steps = await current_catalog().steps({r[1] for r in rows})
        return sorted(
            {r[0] for r in rows if r[1] in steps and steps[r[1]].code == INVITATION_STEP_CODE}
        )

    async def mark_inbox_ignored(self, inbox_uid: uuid.UUID, reason: str) -> None:
        """The event is kept but nothing will be done for it: the consumer claims only ``new``."""
        await self.session.execute(
            text(
                "UPDATE runtime.event_inbox SET status = 'ignored', last_error = :r, "
                "processed_at = now(), updated_by = :sys WHERE uid = :i"
            ),
            {"r": reason, "i": inbox_uid, "sys": SYSTEM},
        )

    async def has_start_event(self, case_uid: uuid.UUID, event_type: str) -> bool:
        """Whether a start event of this type was accepted for the case (an ignored one does not
        count): the case then belongs to an onboarding this runner started."""
        return (
            await self.session.execute(
                text(
                    "SELECT 1 FROM runtime.event_inbox WHERE onboarding_case_uid = :c "
                    "AND event_type = :t AND status <> 'ignored' LIMIT 1"
                ),
                {"c": case_uid, "t": event_type},
            )
        ).first() is not None

    async def notify(self, inbox_uid: uuid.UUID) -> None:
        """Wake the consumer. Delivered at commit, so never for an event that was rolled back."""
        await self.session.execute(
            text("SELECT pg_notify(:c, :u)"), {"c": INBOX_CHANNEL, "u": str(inbox_uid)}
        )

    # ------------------------------------------------------------------ the tenant and the contact

    # ------------------------------------------------------------------ the primary user

    async def lock_opportunity(self, opportunity_id: str) -> None:
        """Serialise the start events of one opportunity until the transaction ends, so the second
        sees the first's case and is ignored instead of being attached to it.

        The wait is bounded (``OPPORTUNITY_LOCK_WAIT_MS``): the holder calls other services while
        it holds the lock, so a slow service must not pile up events that all wait on it and fill
        the intake slots. A wait that runs out is a 503 ``runner_busy``: the sender tries again."""
        await self.session.execute(text(f"SET LOCAL lock_timeout = '{OPPORTUNITY_LOCK_WAIT_MS}ms'"))
        try:
            await self.session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:o, 1))"),
                {"o": opportunity_id},
            )
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "55P03":  # lock_not_available
                raise
            log.warning("opportunity_lock_timed_out", wait_ms=OPPORTUNITY_LOCK_WAIT_MS)
            raise ApiError(503, "runner_busy", "The runner is busy; try again shortly") from None
        # the timeout was for this wait only: the rest of the transaction waits as usual
        await self.session.execute(text("SET LOCAL lock_timeout = 0"))

    # ------------------------------------------------------------------ the onboarding
    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, tenant_uid FROM runtime.onboarding_case WHERE opportunity_id = :o"
                ),
                {"o": opportunity_id},
            )
        ).first()
        return CaseRef(row[0], row[1]) if row else None

    async def case_by_uid(self, case_uid: uuid.UUID) -> CaseRef | None:
        row = (
            await self.session.execute(
                text("SELECT uid, tenant_uid FROM runtime.onboarding_case WHERE uid = :u"),
                {"u": case_uid},
            )
        ).first()
        return CaseRef(row[0], row[1]) if row else None

    async def owning_tenant_uid(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        """The internal tenant that owns the case (ADR-0008)."""
        return (
            await self.session.execute(
                text("SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = :u"),
                {"u": case_uid},
            )
        ).scalar_one_or_none()

    async def case_by_external_ref(self, system: str, external_id: str) -> CaseRef | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT onboarding_case_uid, tenant_uid FROM runtime.external_ref "
                    "WHERE system = :s AND external_id = :e"
                ),
                {"s": system, "e": external_id},
            )
        ).first()
        return CaseRef(row[0], row[1]) if row else None

    async def restart_step(self, case: CaseRef, step_code: str) -> bool:
        """A new run of the step: its one instance (the database allows one for each scope) goes
        back to ``started`` with the next ``run_no``. The actions it plans from now on carry that
        number in their key, so they are queued again. False if the step has not run yet (there
        is nothing to restart: it will start by itself)."""
        version = await self._version_of(case.uid)
        step = (
            next(
                (
                    s
                    for s in await current_catalog().steps_of_version(version)
                    if s.code == step_code
                ),
                None,
            )
            if version is not None
            else None
        )
        if step is None:
            return False
        made = await self.session.execute(
            text(
                "UPDATE runtime.workflow_step_instance i SET run_no = i.run_no + 1, "
                "status = 'started', done_at = NULL, satisfied = false, waiting_on = '{}', "
                "started_at = now(), updated_by = :sys "
                "WHERE i.workflow_step_uid = :step AND i.onboarding_case_uid = :c "
                "AND i.scope = 'onboarding' RETURNING i.uid"
            ),
            {"sys": SYSTEM, "c": case.uid, "step": step.uid},
        )
        instance = made.first()
        if instance is None:
            return False
        # The tasks the earlier run left open (a lookup that stands in for a system, a request) are
        # replaced by the new run's: left open they would show twice.
        await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'cancelled', cancelled_at = now(), "
                "updated_by = :sys WHERE workflow_step_instance_uid = :i "
                "AND status IN ('open', 'in_progress')"
            ),
            {"sys": SYSTEM, "i": instance[0]},
        )
        # The reminders and expiries the earlier run scheduled must not arrive during the new run.
        await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event SET status = 'cancelled', "
                "paused_remaining_seconds = NULL, updated_by = :sys "
                "WHERE workflow_step_instance_uid = :i AND status IN ('scheduled', 'paused')"
            ),
            {"sys": SYSTEM, "i": instance[0]},
        )
        return True

    async def clear_values(self, case: CaseRef, field_keys: list[str]) -> int:
        """Make the current values of these onboarding-level fields no longer current, so the
        facts that read them are false again (a rerun of a lookup). The versions stay as history.
        Returns how many values were cleared."""
        fields = await current_catalog().data_fields_by_key(field_keys)
        cleared = await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_value v SET is_current = false, updated_by = :sys "
                "WHERE v.data_field_uid = ANY(:f) "
                "AND v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL RETURNING v.uid"
            ),
            {"sys": SYSTEM, "c": case.uid, "f": [f.uid for f in fields.values()]},
        )
        return len(cleared.all())

    async def owner_case_pairs(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """The distinct (owner, tenant) pairs of the open cases that have an owner."""
        found = await self.session.execute(
            text(
                "SELECT DISTINCT owner_user_uid, owning_tenant_uid "
                "FROM runtime.onboarding_case "
                "WHERE owner_user_uid IS NOT NULL AND owning_tenant_uid IS NOT NULL "
                f"AND {_OPEN_CASE}"
            )
        )
        return [(r[0], r[1]) for r in found.all()]

    async def release_owners(
        self, pairs: Sequence[tuple[uuid.UUID, uuid.UUID]]
    ) -> list[ReleasedCase]:
        """Take the open cases of each (owner, tenant) pair: they have no owner now, so they are
        the Team Lead's. A case given to someone else since the pair was read keeps its new owner
        (the owner is matched again here). The staff check is not repeated here: an owner who was
        enabled again between the check and this update still loses the cases, and the Team Lead
        names the owner again (a rare, harmless race that keeps the update to one statement).
        Returns what was released, by case. Does not commit."""
        released: list[ReleasedCase] = []
        for owner, tenant in pairs:
            rows = await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case SET owner_user_uid = NULL, "
                    "updated_by = :sys, updated_at = now() "
                    "WHERE owner_user_uid = :o AND owning_tenant_uid = :t "
                    f"AND {_OPEN_CASE} RETURNING uid"
                ),
                {"sys": SYSTEM, "o": owner, "t": tenant},
            )
            released.extend(ReleasedCase(r[0], owner, tenant) for r in rows)
        return sorted(released, key=lambda c: c.case_uid)

    async def release_unqualified_owners(self) -> list[ReleasedCase]:
        """Take every open case from an owner who no longer may own it (AC8), in one session:
        read the pairs, check them (``unqualified_pairs``), release the ones that fail. The
        bridge does the same in three steps so that no database session is held open while the
        user-service answers (``runtime/owner_release.py``). Does not commit."""
        pairs = await self.owner_case_pairs()
        return await self.release_owners(await unqualified_pairs(self.identity, pairs))

    async def record_value(
        self,
        case: CaseRef,
        field: DataField,
        column: str,
        value: Any,
        source: str,
        source_system: str,
        account_uid: uuid.UUID | None = None,
        only_if_absent: bool = False,
    ) -> bool:
        """Record a value of the onboarding as a new version. False if it is the current value.

        ``only_if_absent``: a baseline write. A field that already has a current value is left
        alone, so a late or repeated write of the start values never supersedes a newer value.

        ``account_uid``: the value is of that account (a child site), not of the onboarding.

        A version is never changed: the new row supersedes the current one, which stops being
        current. The same value again changes nothing, so a repeated event is harmless.
        """
        cast = "CAST(:v AS jsonb)" if column == "value_json" else ":v"
        current = (
            await self.session.execute(
                text(
                    f"SELECT uid, version_no, ({column} IS NOT DISTINCT FROM {cast}) "
                    "FROM runtime.onboarding_case_value WHERE onboarding_case_uid = :c "
                    "AND data_field_uid = :f AND is_current "
                    "AND onboarding_case_account_uid IS NOT DISTINCT FROM CAST(:a AS uuid)"
                ),
                {"c": case.uid, "f": field.uid, "v": value, "a": account_uid},
            )
        ).first()
        if current is not None and (current[2] or only_if_absent):
            return False
        if current is not None:
            await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case_value SET is_current = false, "
                    "updated_by = :sys WHERE uid = :u"
                ),
                {"u": current[0], "sys": SYSTEM},
            )
        # The last version, current or not: a value cleared by a restart (``clear_values``) has no
        # current row, and the next version still follows the ones it had.
        last = (
            await self.session.execute(
                text(
                    "SELECT uid, version_no FROM runtime.onboarding_case_value "
                    "WHERE onboarding_case_uid = :c AND data_field_uid = :f "
                    "AND onboarding_case_account_uid IS NOT DISTINCT FROM CAST(:a AS uuid) "
                    "ORDER BY version_no DESC LIMIT 1"
                ),
                {"c": case.uid, "f": field.uid, "a": account_uid},
            )
        ).first()
        await self.session.execute(
            text(
                f"INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, "
                f"onboarding_case_uid, onboarding_case_account_uid, data_field_uid, version_no, "
                f"{column}, source, source_system, supersedes_uid) "
                f"VALUES (:sys, :sys, :t, :c, CAST(:a AS uuid), :f, :n, {cast}, :src, :s, :sup)"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "a": account_uid,
                "f": field.uid,
                "n": (last[1] + 1) if last is not None else 1,
                "v": value,
                "src": source,
                "s": source_system,
                "sup": last[0] if last is not None else None,
            },
        )
        return True

    async def set_value_check(self, case: CaseRef, field_key: str, status: str) -> bool:
        """Set the validation status of the current value of a data field of the onboarding.

        False if the onboarding has no value for that field.
        """
        fields = await current_catalog().data_fields_by_key([field_key])
        if field_key not in fields:
            return False
        found = (
            await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case_value v SET validation_status = :s, "
                    "updated_by = :sys WHERE v.data_field_uid = :f "
                    "AND v.onboarding_case_uid = :c AND v.onboarding_case_account_uid IS NULL "
                    "AND v.is_current RETURNING v.uid"
                ),
                {"s": status, "f": fields[field_key].uid, "c": case.uid, "sys": SYSTEM},
            )
        ).first()
        return found is not None

    async def reason_code_exists(self, scope: str, code_key: str) -> bool:
        return await current_catalog().reason_code_uid(scope, code_key) is not None

    async def record_decision(
        self,
        case: CaseRef,
        kind: str,
        outcome: str,
        decided_by: str,
        details: dict[str, str] | None = None,
    ) -> bool:
        """Record a decision about the onboarding as a new version. False if it is the current one.

        A decision is never changed: a different outcome becomes the next version and the old one
        stops being current. The same outcome again changes nothing.
        """
        current = (
            await self.session.execute(
                text(
                    "SELECT uid, version_no, outcome FROM runtime.onboarding_case_decision "
                    "WHERE onboarding_case_uid = :c AND kind = :k "
                    "AND onboarding_case_account_uid IS NULL AND is_current"
                ),
                {"c": case.uid, "k": kind},
            )
        ).first()
        if current is not None and current[2] == outcome:
            return False
        if current is not None:
            await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case_decision SET is_current = false, "
                    "updated_by = :sys WHERE uid = :u"
                ),
                {"u": current[0], "sys": SYSTEM},
            )
        await self.session.execute(
            text(
                "INSERT INTO runtime.onboarding_case_decision (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, kind, version_no, outcome, decided_by, details) "
                "VALUES (:sys, :sys, :t, :c, :k, :n, :o, :by, CAST(:d AS jsonb))"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "k": kind,
                "n": (current[1] + 1) if current is not None else 1,
                "o": outcome,
                "by": decided_by,
                "d": json.dumps(details or {}),
            },
        )
        return True
