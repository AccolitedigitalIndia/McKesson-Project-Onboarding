"""`CaseSource` backed by the portal database, through the shared `mckesson_db` models.

Selected with `CASE_SOURCE=db`. Reads cases from `runtime.onboarding_case` and staff from
`onboard.user` / `user_group` / `auth_group`. Assign writes `owner_user_uid` with one conditional
UPDATE. Release is still refused (`not_supported`) until the workflow owns it. Fields the database
does not hold yet take neutral values (no made-up estimates): priority `standard`, estimated value
0, no go-live date, no blocker, no issues, no team progress, no last sync.

The sales rep: the database has no opportunity owner yet. Until it does, a case's rep is the user
who created it only when that user is an active Sales AE (`bd.sales_ae`) in the tenant that owns
the case; otherwise the rep is unknown (None), never a system or service user's id.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.cases.records import CaseExtras, CaseRecord, IncomingRecord, StaffRecord, TaskRecord
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, StaffNotFoundError
from app.db.engine import get_sessionmaker
from mckesson_db.access import TenantScope
from mckesson_db.models import AuthGroup, OnboardingCase, Tenant, User, UserGroup
from mckesson_logging import get_logger
from shared_api import (
    CaseHealth,
    CasePriority,
    CaseStatus,
    StaffRole,
    WaitingOnParty,
    WorkFunction,
)
from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

# A case is live while it is in onboarding. Maps to in_progress in the queue.
LIVE_STATUSES = ("active", "on_hold", "postponed")
ASSIGNABLE_GROUP = StaffRole.onboarding_specialist.value
SALES_REP_GROUP = StaffRole.bd_sales_ae.value


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _holds_group_in_owning_tenant(user_uid: Any, group_name: str) -> Any:
    """EXISTS: `user_uid` is an active internal user holding `group_name` in the tenant that owns
    the case (correlated to `OnboardingCase`)."""
    return (
        select(UserGroup.uid)
        .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
        .join(User, User.uid == UserGroup.user_uid)
        .where(
            UserGroup.user_uid == user_uid,
            UserGroup.tenant_uid == OnboardingCase.owning_tenant_uid,
            User.user_type == "internal",
            User.status == "active",
            AuthGroup.group_name == group_name,
        )
        .correlate(OnboardingCase)
        .exists()
    )


_CASE_COLUMNS = (
    OnboardingCase.uid,
    OnboardingCase.opportunity_id,
    OnboardingCase.status,
    OnboardingCase.started_at,
    OnboardingCase.owner_user_uid,
    OnboardingCase.created_by,
    OnboardingCase.owning_tenant_uid,
    Tenant.name.label("practice"),
    _holds_group_in_owning_tenant(OnboardingCase.created_by, SALES_REP_GROUP).label(
        "created_by_is_rep"
    ),
)


def _case_query() -> Select[Any]:
    """Every case that is not in the trash, with the customer practice's name."""
    return (
        select(*_CASE_COLUMNS)
        .join(Tenant, Tenant.uid == OnboardingCase.tenant_uid)
        .where(OnboardingCase.trashed_at.is_(None))
    )


def _status(raw: str) -> CaseStatus:
    if raw == "complete":
        return CaseStatus.complete
    if raw == "cancelled":
        return CaseStatus.declined
    # active, on_hold and postponed all count as in onboarding until the workflow says more.
    return CaseStatus.in_progress


def _staff_roles(names: Iterable[str]) -> tuple[StaffRole, ...]:
    valid = {r.value for r in StaffRole}
    return tuple(StaffRole(n) for n in dict.fromkeys(names) if n in valid)


@dataclass
class _Person:
    name: str
    email: str
    groups: list[str] = field(default_factory=list)
    tenants: set[uuid.UUID] = field(default_factory=set)
    specialist_tenants: set[uuid.UUID] = field(default_factory=set)


def aggregate_staff(rows: Iterable[Mapping[str, Any]]) -> list[StaffRecord]:
    """One `StaffRecord` per person from their (user, group, tenant) rows, whatever the order.

    `assignable_tenant_uids` is every tenant where the person holds `onboarding.specialist`, so a
    person in several internal tenants is offered for the cases of each one the database guard of
    `assign_owner` accepts. `tenant_uid` is chosen deterministically: the first specialist tenant,
    else the first tenant, by uuid.
    """
    people: dict[uuid.UUID, _Person] = {}
    for r in rows:
        person = people.setdefault(r["uid"], _Person(name=r["display_name"], email=r["email"]))
        person.groups.append(r["group_name"])
        person.tenants.add(r["tenant_uid"])
        if r["group_name"] == ASSIGNABLE_GROUP:
            person.specialist_tenants.add(r["tenant_uid"])
    return [
        StaffRecord(
            id=str(uid),
            name=str(p.name),
            email=str(p.email),
            roles=_staff_roles(sorted(p.groups)),
            tenant_uid=min(p.specialist_tenants or p.tenants),
            assignable_tenant_uids=frozenset(p.specialist_tenants),
            tenant_uids=frozenset(p.tenants),
        )
        for uid, p in sorted(people.items(), key=lambda item: (item[1].email.lower(), item[0]))
    ]


def to_case_record(r: Mapping[str, Any], today: date) -> CaseRecord:
    """A `runtime.onboarding_case` row (from `_case_query`) as the BFF's `CaseRecord`."""
    started_on = r["started_at"].astimezone(UTC).date()
    return CaseRecord(
        id=str(r["uid"]),
        number=r["opportunity_id"],
        practice=r["practice"],
        specialty="",
        priority=CasePriority.standard,
        estimated_value=0.0,
        owner_id=str(r["owner_user_uid"]) if r["owner_user_uid"] else None,
        # See the module docstring: the creator only when they are a Sales AE of the case's
        # tenant, otherwise unknown.
        sales_rep_id=str(r["created_by"]) if r["created_by_is_rep"] else None,
        status=_status(r["status"]),
        health=CaseHealth.on_track,
        go_live=None,
        days_in_queue=max((today - started_on).days, 0),
        stages={fn: 0 for fn in WorkFunction},
        waiting_party=WaitingOnParty.nobody,
        tenant_uid=r["owning_tenant_uid"],
    )


def _parse_uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError, AttributeError):
        return None


async def _refusal_reason(db: AsyncSession, case_uid: uuid.UUID) -> str:
    """Why the assign did not happen. Only called after the conditional UPDATE matched nothing."""
    row = (
        await db.execute(
            select(OnboardingCase.status, OnboardingCase.trashed_at).where(
                OnboardingCase.uid == case_uid
            )
        )
    ).first()
    if row is None or row.trashed_at is not None:
        return "not_found"
    if row.status not in LIVE_STATUSES:
        return "not_live"
    return "unknown_assignee"


class DbCaseSource:
    name = "db"

    async def _staff_rows(self, email: str | None = None) -> list[StaffRecord]:
        """Every active internal staff member, or only the one with this (lower-case) email."""
        started = time.perf_counter()
        async with get_sessionmaker()() as db:
            rows = (
                (
                    await db.execute(
                        select(
                            User.uid,
                            User.display_name,
                            User.email,
                            AuthGroup.group_name,
                            UserGroup.tenant_uid,
                        )
                        .select_from(UserGroup)
                        .join(User, User.uid == UserGroup.user_uid)
                        .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
                        .where(User.user_type == "internal", User.status == "active")
                        .where(func.lower(User.email) == email if email else True)
                        .order_by(User.email, User.uid, UserGroup.tenant_uid, AuthGroup.group_name)
                    )
                )
                .mappings()
                .all()
            )
        staff = aggregate_staff(rows)
        log.info("case_staff_read", staff_count=len(staff), duration_ms=_ms(started))
        return staff

    async def staff(self) -> Sequence[StaffRecord]:
        return await self._staff_rows()

    async def cases(self, scope: TenantScope) -> Sequence[CaseRecord]:
        started = time.perf_counter()
        query = _case_query().order_by(OnboardingCase.started_at)
        if not scope.everything:
            # no tenants means nothing: an empty IN matches no row, never "no filter"
            query = query.where(OnboardingCase.owning_tenant_uid.in_(scope.tenant_uids))
        async with get_sessionmaker()() as db:
            rows = (await db.execute(query)).mappings().all()
        today = datetime.now(UTC).date()
        cases = [to_case_record(r, today) for r in rows]
        log.info("case_list_read", case_count=len(cases), duration_ms=_ms(started))
        return cases

    async def incoming(self) -> Sequence[IncomingRecord]:
        return []

    async def last_synced_at(self) -> datetime | None:
        # Nothing is synced from an outside system: the read is live, so there is no sync time.
        return None

    async def identify(self, *, role: StaffRole, email: str) -> StaffRecord:
        wanted = email.strip().lower()
        for person in await self._staff_rows(email=wanted):
            if person.email.lower() == wanted and role in person.roles:
                return person
        raise StaffNotFoundError(role.value)

    async def assign_owner(self, case_id: str, owner_id: str, *, actor_id: str) -> CaseRecord:
        started = time.perf_counter()

        def refused(reason: str, **extra: float) -> None:
            log.warning(
                "case_assign_refused",
                case_id=case_id,
                owner_id=owner_id,
                actor_id=actor_id,
                reason=reason,
                duration_ms=_ms(started),
                **extra,
            )

        case_uid = _parse_uuid(case_id)
        if case_uid is None:
            refused("invalid_id")
            raise CaseNotFoundError(case_id)
        owner_uid = _parse_uuid(owner_id)
        if owner_uid is None:
            refused("unknown_assignee")
            raise CaseActionRefusedError("unknown_assignee")
        actor_uid = _parse_uuid(actor_id)
        if actor_uid is None:
            refused("refused")
            raise CaseActionRefusedError("refused")

        # The owner must be an active internal user with the onboarding.specialist group in the
        # tenant that owns the case. Checked inside the same UPDATE as the write.
        assign = (
            update(OnboardingCase)
            .where(
                OnboardingCase.uid == case_uid,
                OnboardingCase.trashed_at.is_(None),
                OnboardingCase.status.in_(LIVE_STATUSES),
                _holds_group_in_owning_tenant(owner_uid, ASSIGNABLE_GROUP),
            )
            .values(owner_user_uid=owner_uid, updated_by=actor_uid)
            .execution_options(synchronize_session=False)
        )
        async with get_sessionmaker()() as db:
            result = await db.execute(assign)
            if result.rowcount == 1:
                row = (
                    (await db.execute(_case_query().where(OnboardingCase.uid == case_uid)))
                    .mappings()
                    .one()
                )
                await db.commit()
                log.info(
                    "case_owner_written",
                    case_id=case_id,
                    owner_id=owner_id,
                    actor_id=actor_id,
                    duration_ms=_ms(started),
                )
                return to_case_record(row, datetime.now(UTC).date())
            await db.rollback()
            # Nothing changed: find out which precondition failed, for the caller.
            lookup_started = time.perf_counter()
            reason = await _refusal_reason(db, case_uid)
            lookup_ms = _ms(lookup_started)
        refused(reason, lookup_ms=lookup_ms)
        if reason == "not_found":
            raise CaseNotFoundError(case_id)
        raise CaseActionRefusedError(reason)

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        log.warning("db_case_action_not_supported", action="release")
        raise CaseActionRefusedError("not_supported")

    # ── Case Details ──────────────────────────────────────────────────────────────────────────
    # The database holds no contacts, history, system-of-record links, tasks or review for a case
    # yet. The page opens with what the queue row gives, lists no task and offers nothing to act
    # on, rather than failing: the dashboard links to it.

    async def _case(self, case_id: str) -> CaseRecord:
        """One case, read by its id (not the whole list: the page asks for it more than once)."""
        case_uid = _parse_uuid(case_id)
        if case_uid is None:
            raise CaseNotFoundError(case_id)
        started = time.perf_counter()
        async with get_sessionmaker()() as db:
            row = (
                (await db.execute(_case_query().where(OnboardingCase.uid == case_uid)))
                .mappings()
                .first()
            )
        log.info(
            "case_read", case_id=str(case_uid), found=row is not None, duration_ms=_ms(started)
        )
        if row is None:
            raise CaseNotFoundError(case_id)
        return to_case_record(row, datetime.now(UTC).date())

    async def case_extras(self, case_id: str) -> CaseExtras:
        case = await self._case(case_id)
        opened = datetime.now(UTC).date() - timedelta(days=case.days_in_queue)
        return CaseExtras(created_on=opened)

    async def task_cases(self, role: StaffRole) -> Collection[str]:
        return frozenset()  # no tasks in the database yet

    async def tasks(self, case_id: str) -> Sequence[TaskRecord]:
        await self._case(case_id)  # an unknown case has no Tasks page, not an empty one
        return ()

    async def answer_task(
        self,
        case_id: str,
        task_id: str,
        *,
        answer: str,
        actor_id: str,
        note: str | None = None,
        values: Mapping[str, str] | None = None,
        owner_id: str | None = None,
    ) -> TaskRecord:
        log.warning("db_case_action_not_supported", action="answer_task")
        raise CaseActionRefusedError("not_supported")

    async def settle_release_issue(
        self,
        case_id: str,
        issue_id: str,
        *,
        actor_id: str,
        override: bool,
        use_external: bool = False,
        note: str | None = None,
    ) -> CaseRecord:
        log.warning("db_case_action_not_supported", action="settle_release_issue")
        raise CaseActionRefusedError("not_supported")

    async def change_release_config(
        self, case_id: str, key: str, *, actor_id: str, value: str, reason: str
    ) -> CaseRecord:
        log.warning("db_case_action_not_supported", action="change_release_config")
        raise CaseActionRefusedError("not_supported")
