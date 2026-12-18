"""The SQL of the event listener: definitions and prerequisite actions, the inbox, the case.

Every runtime row is written by the system user (created_by is NOT NULL). No function here logs a
value: the callers log ids and counts only.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels import INBOX_CHANNEL
from app.errors import ApiError

SYSTEM = str(SYSTEM_USER_UID)
# The step that invites the customer's primary contact and waits for the sign-in: the one place
# that names it. A bounced invitation only matters to a case whose instance of this step is started.
INVITATION_STEP_CODE = "S02"
# TODO: phase 1 has one internal tenant that works every case, Provider Solutions. Take the owner
# from a rule (the customer type, a queue) once another internal group takes cases (ADR-0008).
OWNING_TENANT = str(PROVIDER_SOLUTIONS_TENANT_UID)

# A case that is not closed: the ones whose owner matters (cancelled and complete are history).
_OPEN_CASE = "status IN ('active', 'on_hold', 'postponed')"
# Who may own a case: an active internal user who holds an active role in the tenant that works the
# case. Revoking the role, removing the tenant membership (it deletes the role rows), disabling the
# user and deactivating the role all end it. ``assign_owner`` and ``release_unqualified_owners``
# both use it, so a case is never given to someone it would at once be taken from. ``{owner}`` and
# ``{tenant}`` are SQL expressions for the user uid and the case's ``owning_tenant_uid``.
_OWNER_QUALIFIES = (
    'EXISTS (SELECT 1 FROM onboard."user" u WHERE u.uid = {owner} '
    "AND u.user_type = 'internal' AND u.status = 'active' "
    "AND EXISTS (SELECT 1 FROM onboard.user_group ug "
    "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
    "WHERE ug.user_uid = u.uid AND ug.tenant_uid = {tenant} AND g.is_active))"
)


@dataclass(frozen=True)
class Definition:
    uid: uuid.UUID
    event_type: str
    source_system: str
    statuses: list[str] | None
    description: str | None = None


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
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------ config
    async def definition(self, event_type: str) -> Definition | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, event_type, source_system, statuses, description "
                    "FROM config.event_definition WHERE event_type = :t"
                ),
                {"t": event_type},
            )
        ).first()
        if row is None:
            return None
        return Definition(row[0], row[1], row[2], list(row[3]) if row[3] else None, row[4])

    async def prerequisite_actions(self, definition_uid: uuid.UUID) -> list[ConfiguredAction]:
        """What to do before passing this event on, in order. Only enabled, approved rows count:
        ``enabled`` is the kill switch, and a draft is not run."""
        rows = await self.session.execute(
            text(
                "SELECT position, action_type, params FROM config.event_prerequisite_action "
                "WHERE event_definition_uid = :d AND enabled "
                "AND status IN ('approved', 'published') ORDER BY position"
            ),
            {"d": definition_uid},
        )
        return [
            ConfiguredAction(r[0], r[1], r[2] if isinstance(r[2], dict) else json.loads(r[2]))
            for r in rows
        ]

    async def customer_type_uid(self, key: str) -> uuid.UUID | None:
        return (
            await self.session.execute(
                text("SELECT uid FROM config.customer_type WHERE customer_type_key = :k"),
                {"k": key},
            )
        ).scalar_one_or_none()

    async def current_version_uid(
        self, customer_type_uid: uuid.UUID, *, for_child: bool = False
    ) -> uuid.UUID | None:
        """The published version a new onboarding of this customer type starts on.

        The assignment for the type itself wins over the default (no customer type); only an
        approved or published assignment that is valid now counts, and only a published version.
        ``for_child`` picks the assignments for child onboardings (child-only workflows): a root
        onboarding is never given one, and a child never gets a parent workflow.
        """
        return (
            await self.session.execute(
                text(
                    "SELECT cv.workflow_version_uid FROM config.workflow_for_customer_type a "
                    "JOIN config.workflow_current_version cv ON cv.workflow_uid = a.workflow_uid "
                    "JOIN config.workflow_version v ON v.uid = cv.workflow_version_uid "
                    "WHERE a.status IN ('approved', 'published') AND v.status = 'published' "
                    "AND a.for_child = :child "
                    "AND (a.customer_type_uid = :ct OR a.customer_type_uid IS NULL) "
                    "AND a.valid_from <= now() AND (a.valid_to IS NULL OR a.valid_to > now()) "
                    "ORDER BY (a.customer_type_uid IS NULL), a.valid_from DESC LIMIT 1"
                ),
                {"ct": customer_type_uid, "child": for_child},
            )
        ).scalar_one_or_none()

    async def data_fields(self, keys: list[str]) -> dict[str, DataField]:
        if not keys:
            return {}
        found = await self.session.execute(
            text(
                "SELECT field_key, uid, data_type FROM config.data_field WHERE field_key = ANY(:k)"
            ),
            {"k": keys},
        )
        return {r[0]: DataField(r[1], r[2]) for r in found}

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

    async def bounced_contacts(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None = None
    ) -> list[tuple[uuid.UUID, str, datetime]]:
        """The contacts whose invitation bounce is on record and not cleared by a later send:
        (user, Okta event id, when it bounced), oldest first. A person who has been sent a new
        invitation since (the BFF's record is cleared then) is not listed. ``after`` is the
        (bounced at, user) of the last contact of the page before: the next page starts past it,
        so a long list is read to its end and a pass never re-reads the same oldest ones."""
        keyset = "AND (a.invitation_bounced_at, a.user_uid) > (:at, :uid) " if after else ""
        params: dict[str, object] = {"n": limit}
        if after:
            params.update(at=after[0], uid=after[1])
        found = await self.session.execute(
            text(
                "SELECT a.user_uid, a.invitation_bounce_event_id, a.invitation_bounced_at "
                "FROM onboard.user_addon_info a "
                "WHERE a.invitation_bounced_at IS NOT NULL "
                "AND a.invitation_bounce_event_id IS NOT NULL "
                "AND (a.invitation_bounce_cleared_at IS NULL "
                "OR a.invitation_bounce_cleared_at < a.invitation_bounced_at) "
                f"{keyset}"
                "ORDER BY a.invitation_bounced_at, a.user_uid LIMIT :n"
            ),
            params,
        )
        return [(r[0], str(r[1]), r[2]) for r in found]

    async def cases_awaiting_invitation(
        self, user_uid: uuid.UUID, occurred_at: datetime | None = None
    ) -> list[uuid.UUID]:
        """The cases that wait on this person's invitation: a tenant the person belongs to, where
        they are the primary contact, and the invitation step is started (so the customer has not
        signed in: that ends the step). A held case counts (its events wait for the resume); a
        cancelled or finished one does not. A bounce is about an address, so every such case is
        affected. Nothing records which invitation went to which case: this is the inference.
        ``occurred_at``, when given, drops a case whose current run of the step began after the
        bounce (a late hook for an address that has been corrected since)."""
        found = await self.session.execute(
            text(
                "SELECT DISTINCT c.uid FROM runtime.onboarding_case c "
                "JOIN onboard.user_tenant ut ON ut.tenant_uid = c.tenant_uid AND ut.user_uid = :u "
                "JOIN onboard.user_addon_info a ON a.user_uid = ut.user_uid AND a.is_primary "
                "JOIN runtime.workflow_step_instance i ON i.onboarding_case_uid = c.uid "
                "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                "WHERE c.status IN ('active', 'on_hold') AND s.code = :step "
                "AND i.status = 'started' "
                "AND (CAST(:at AS timestamptz) IS NULL "
                "OR i.started_at <= CAST(:at AS timestamptz)) "
                "ORDER BY c.uid"
            ),
            {"u": user_uid, "step": INVITATION_STEP_CODE, "at": occurred_at},
        )
        return [row[0] for row in found]

    async def notify(self, inbox_uid: uuid.UUID) -> None:
        """Wake the consumer. Delivered at commit, so never for an event that was rolled back."""
        await self.session.execute(
            text("SELECT pg_notify(:c, :u)"), {"c": INBOX_CHANNEL, "u": str(inbox_uid)}
        )

    # ------------------------------------------------------------------ the tenant and the contact
    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        """The customer tenant with this code, and whether this call created it.

        A customer tenant is always external. The code comes from the opportunity, so the same
        event sent again finds the tenant it made.
        """
        try:
            created = (
                await self.session.execute(
                    text(
                        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, "
                        "updated_by) VALUES (:code, 'external', :name, :sys, :sys) "
                        "ON CONFLICT (tenant_code) DO NOTHING RETURNING uid"
                    ),
                    {"code": code, "name": name, "sys": SYSTEM},
                )
            ).scalar_one_or_none()
        except DBAPIError as exc:
            # The worker does not check a tenant code, but the table does (its format and its
            # length). Say so, instead of a 500 that tells the person nothing.
            if "tenant_code_format_ck" in str(exc.orig) or "value too long" in str(exc.orig):
                raise ApiError(
                    422,
                    "tenant_code_rejected",
                    "The database does not accept this tenant code: it takes capital letters, "
                    "digits and _, starting with a letter, up to 25 characters",
                ) from None
            raise
        if created is not None:
            return created, True
        existing = (
            await self.session.execute(
                text(
                    "SELECT uid FROM onboard.tenant "
                    "WHERE tenant_code = :code AND tenant_type = 'external'"
                ),
                {"code": code},
            )
        ).scalar_one_or_none()
        if existing is None:
            # the code is an internal tenant's: never a customer's
            raise ApiError(
                409, "tenant_code_taken", "This tenant code already belongs to another tenant"
            )
        return existing, False

    async def case_opportunities(self, tenant_uid: uuid.UUID) -> list[str]:
        """The opportunities of the onboardings that are in this tenant (none for a tenant that is
        not a customer's onboarding)."""
        rows = await self.session.execute(
            text("SELECT opportunity_id FROM runtime.onboarding_case WHERE tenant_uid = :t"),
            {"t": tenant_uid},
        )
        return [r[0] for r in rows]

    async def create_user(
        self,
        tenant_uid: uuid.UUID,
        email: str,
        display_name: str,
        is_primary: bool,
        status: str,
    ) -> tuple[uuid.UUID, bool]:
        """The external user for this email in the tenant, and whether this call created the user.

        There is one external user per email (a database rule), so a person who is already a user,
        for another customer, is not made again: they are added to this tenant. A new user gets the
        given status, with no invitation sent: the invitation is the workflow's step.
        """
        existing = (
            await self.session.execute(
                text(
                    'SELECT uid FROM onboard."user" '
                    "WHERE user_type = 'external' AND lower(email) = lower(:e)"
                ),
                {"e": email},
            )
        ).scalar_one_or_none()
        created = existing is None
        user_uid = existing
        if user_uid is None:
            user_uid = (
                await self.session.execute(
                    text(
                        'INSERT INTO onboard."user" (user_type, email, display_name, status, '
                        "created_by, updated_by) VALUES ('external', :e, :n, :s, :sys, :sys) "
                        "RETURNING uid"
                    ),
                    {"e": email, "n": display_name, "s": status, "sys": SYSTEM},
                )
            ).scalar_one()
            await self.session.execute(
                text(
                    "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, "
                    "is_primary, created_by, updated_by) "
                    "VALUES (:u, 'external', :e, :p, :sys, :sys)"
                ),
                {"u": user_uid, "e": email, "p": is_primary, "sys": SYSTEM},
            )
        await self.session.execute(
            text(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
                "VALUES (:u, :t, :sys, :sys) ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
            ),
            {"u": user_uid, "t": tenant_uid, "sys": SYSTEM},
        )
        return user_uid, created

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

    async def case_owner(self, case_uid: uuid.UUID) -> uuid.UUID | None:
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

    async def create_case(
        self,
        tenant_uid: uuid.UUID,
        opportunity_id: str,
        customer_type_uid: uuid.UUID,
        version_uid: uuid.UUID,
    ) -> tuple[CaseRef, bool]:
        """The onboarding for this opportunity, and whether this call created it."""
        created = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, "
                    "owning_tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) "
                    "VALUES (:sys, :sys, :t, :own, :o, :ct, :v) "
                    "ON CONFLICT (opportunity_id) DO NOTHING RETURNING uid"
                ),
                {
                    "sys": SYSTEM,
                    "t": tenant_uid,
                    "own": OWNING_TENANT,
                    "o": opportunity_id,
                    "ct": customer_type_uid,
                    "v": version_uid,
                },
            )
        ).scalar_one_or_none()
        if created is None:
            existing = await self.case_by_opportunity(opportunity_id)
            assert existing is not None  # the conflict proves it exists
            return existing, False
        await self.session.execute(
            text(
                "INSERT INTO runtime.onboarding_status_history "
                "(created_by, tenant_uid, onboarding_case_uid, from_status, to_status, changed_by) "
                "VALUES (:sys, :t, :c, NULL, 'active', 'system')"
            ),
            {"sys": SYSTEM, "t": tenant_uid, "c": created},
        )
        return CaseRef(created, tenant_uid), True

    async def restart_step(self, case: CaseRef, step_code: str) -> bool:
        """A new run of the step: its one instance (the database allows one for each scope) goes
        back to ``started`` with the next ``run_no``. The actions it plans from now on carry that
        number in their key, so they are queued again. False if the step has not run yet (there
        is nothing to restart: it will start by itself)."""
        made = await self.session.execute(
            text(
                "UPDATE runtime.workflow_step_instance i SET run_no = i.run_no + 1, "
                "status = 'started', done_at = NULL, satisfied = false, waiting_on = '{}', "
                "started_at = now(), updated_by = :sys FROM config.workflow_step s "
                "WHERE s.uid = i.workflow_step_uid AND i.onboarding_case_uid = :c "
                "AND s.code = :code AND i.scope = 'onboarding' RETURNING i.uid"
            ),
            {"sys": SYSTEM, "c": case.uid, "code": step_code},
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
        cleared = await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_value v SET is_current = false, updated_by = :sys "
                "FROM config.data_field f WHERE f.uid = v.data_field_uid AND f.field_key = ANY(:k) "
                "AND v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL RETURNING v.uid"
            ),
            {"sys": SYSTEM, "c": case.uid, "k": field_keys},
        )
        return len(cleared.all())

    async def assign_owner(self, case: CaseRef, user_uid: uuid.UUID) -> uuid.UUID | None:
        """Make this internal user the owner of the case. Returns the earlier owner, if any.

        Only an active internal user who holds an active role in the case's own internal tenant
        (``owning_tenant_uid``) can own it (422 ``owner_not_allowed`` otherwise): the rule
        ``release_unqualified_owners`` keeps. Being in the super tenant is visibility, not
        membership of the tenant that works the case.
        """
        qualifies = _OWNER_QUALIFIES.format(
            owner=":u",
            tenant="(SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = :c)",
        )
        ok = (
            await self.session.execute(
                text(f"SELECT 1 WHERE {qualifies}"),
                {"u": user_uid, "c": case.uid},
            )
        ).first()
        if ok is None:
            raise ApiError(
                422,
                "owner_not_allowed",
                "The owner must be an active internal user with a role in the case's tenant",
            )
        previous = (
            await self.session.execute(
                text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case.uid},
            )
        ).scalar_one_or_none()
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case SET owner_user_uid = :u, updated_by = :sys, "
                "updated_at = now() WHERE uid = :c"
            ),
            {"u": user_uid, "sys": SYSTEM, "c": case.uid},
        )
        return previous

    async def release_unqualified_owners(self) -> list[ReleasedCase]:
        """Take every open case from an owner who no longer may own it (AC8): their access was
        removed, so the case has no owner and is the Team Lead's. One statement, so a case is never
        half released. Returns what was released, by case; nothing is returned for a case that
        still has a valid owner, so a second call releases nothing. Does not commit."""
        qualifies = _OWNER_QUALIFIES.format(owner="owner_user_uid", tenant="owning_tenant_uid")
        released = await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case c SET owner_user_uid = NULL, "
                "updated_by = :sys, updated_at = now() "
                "FROM (SELECT uid, owner_user_uid, owning_tenant_uid "
                "FROM runtime.onboarding_case "
                f"WHERE owner_user_uid IS NOT NULL AND owning_tenant_uid IS NOT NULL "
                f"AND {_OPEN_CASE} AND NOT {qualifies} FOR UPDATE) old "
                "WHERE c.uid = old.uid "
                "RETURNING c.uid, old.owner_user_uid, old.owning_tenant_uid"
            ),
            {"sys": SYSTEM},
        )
        return sorted((ReleasedCase(r[0], r[1], r[2]) for r in released), key=lambda c: c.case_uid)

    async def add_external_ref(
        self,
        case: CaseRef,
        system: str,
        external_id: str,
        account_uid: uuid.UUID | None = None,
    ) -> None:
        """Record an id of another system against the onboarding (or one of its accounts), so
        later events can find it."""
        await self.session.execute(
            text(
                "INSERT INTO runtime.external_ref (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, onboarding_case_account_uid, system, external_id) "
                "VALUES (:sys, :sys, :t, :c, :a, :s, :e) "
                "ON CONFLICT (system, external_id) DO NOTHING"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "a": account_uid,
                "s": system,
                "e": external_id,
            },
        )

    async def salesforce_id_owner(self, external_id: str) -> uuid.UUID | None:
        """The onboarding that already holds this Salesforce id against one of its accounts."""
        return (
            await self.session.execute(
                text(
                    "SELECT onboarding_case_uid FROM runtime.external_ref "
                    "WHERE system = 'salesforce' AND external_id = :e"
                ),
                {"e": external_id},
            )
        ).scalar_one_or_none()

    async def create_account(
        self,
        case: CaseRef,
        key: str,
        name: str,
        parent_uid: uuid.UUID | None,
    ) -> tuple[uuid.UUID, bool]:
        """An account of the onboarding, and whether this call created it. The same key again
        finds the account it made."""
        created = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case_account (created_by, updated_by, "
                    "tenant_uid, "
                    "onboarding_case_uid, account_key, name, parent_account_uid) "
                    "VALUES (:sys, :sys, :t, :c, :k, :n, :p) "
                    "ON CONFLICT (onboarding_case_uid, account_key) DO NOTHING RETURNING uid"
                ),
                {
                    "sys": SYSTEM,
                    "t": case.tenant_uid,
                    "c": case.uid,
                    "k": key,
                    "n": name,
                    "p": parent_uid,
                },
            )
        ).scalar_one_or_none()
        if created is not None:
            return created, True
        existing = (
            await self.session.execute(
                text(
                    "SELECT uid FROM runtime.onboarding_case_account "
                    "WHERE onboarding_case_uid = :c AND account_key = :k"
                ),
                {"c": case.uid, "k": key},
            )
        ).scalar_one()
        return existing, False

    async def record_value(
        self,
        case: CaseRef,
        field: DataField,
        column: str,
        value: Any,
        source: str,
        source_system: str,
        account_uid: uuid.UUID | None = None,
    ) -> bool:
        """Record a value of the onboarding as a new version. False if it is the current value.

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
        if current is not None and current[2]:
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
        found = (
            await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case_value v SET validation_status = :s, "
                    "updated_by = :sys FROM config.data_field f "
                    "WHERE f.uid = v.data_field_uid AND f.field_key = :k "
                    "AND v.onboarding_case_uid = :c AND v.onboarding_case_account_uid IS NULL "
                    "AND v.is_current RETURNING v.uid"
                ),
                {"s": status, "k": field_key, "c": case.uid, "sys": SYSTEM},
            )
        ).first()
        return found is not None

    async def reason_code_exists(self, scope: str, code_key: str) -> bool:
        found = await self.session.execute(
            text("SELECT 1 FROM config.reason_code WHERE scope = :s AND code_key = :k"),
            {"s": scope, "k": code_key},
        )
        return found.first() is not None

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
