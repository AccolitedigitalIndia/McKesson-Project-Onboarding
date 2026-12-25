"""`CaseSource` backed by the portal database, through the shared `mckesson_db` models.

Selected with `CASE_SOURCE=db`. Reads cases from `runtime.onboarding_case` and staff from
`onboard.user` / `user_group` / `auth_group`. Assign writes `owner_user_uid` with one conditional
UPDATE. Release and task answers go to the workflow runner as the acting person (`RunnerTasks`).
Fields the database does not hold yet take neutral values (no made-up estimates): priority
`standard`, estimated value 0, no go-live date, no blocker, no issues, no team progress, no last
sync.

The sales rep: the database has no opportunity owner yet. Until it does, a case's rep is the user
who created it only when that user is an active Sales AE (`bd.sales_ae`) in the tenant that owns
the case; otherwise the rep is unknown (None), never a system or service user's id.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.cases.acting import Acting, acting
from app.cases.records import (
    CaseExtras,
    CaseRecord,
    IncomingRecord,
    ReleaseFieldRecord,
    ReleaseIssueRecord,
    ReleaseReview,
    StaffRecord,
    TaskAnswerDef,
    TaskRecord,
)
from app.cases.runner_client import RunnerTasks
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, StaffNotFoundError
from app.cases.tasks import RELEASE_EVENT
from app.db.engine import get_sessionmaker
from mckesson_db.access import TenantScope, tenant_scope
from mckesson_db.constants import SUPER_TENANT_UID
from mckesson_db.models import AuthGroup, OnboardingCase, Task, Tenant, User, UserGroup
from mckesson_logging import get_logger
from shared_api import (
    CaseHealth,
    CaseOutcome,
    CasePriority,
    CaseStatus,
    StaffRole,
    WaitingOnParty,
    WorkFunction,
)
from sqlalchemy import Select, and_, func, literal_column, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

# A case is live while it is in onboarding. Maps to in_progress in the queue.
LIVE_STATUSES = ("active", "on_hold", "postponed")
ASSIGNABLE_GROUP = StaffRole.onboarding_specialist.value
SALES_REP_GROUP = StaffRole.bd_sales_ae.value


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def extra_pool_tenants(assigner: TenantScope | None) -> frozenset[uuid.UUID]:
    """Tenants besides the case's own that the assigner may pick an owner from (McKesson only)."""
    return (
        frozenset({SUPER_TENANT_UID})
        if assigner is not None and assigner.everything
        else frozenset()
    )


def _holds_group_in_owning_tenant(
    user_uid: Any, group_name: str, also_in: frozenset[uuid.UUID] = frozenset()
) -> Any:
    """EXISTS: `user_uid` is an active internal user holding `group_name` in the tenant that owns
    the case (correlated to `OnboardingCase`). A revoked assignment or an inactive group does not
    count."""
    return (
        select(UserGroup.uid)
        .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
        .join(User, User.uid == UserGroup.user_uid)
        .where(
            UserGroup.user_uid == user_uid,
            or_(
                UserGroup.tenant_uid == OnboardingCase.owning_tenant_uid,
                UserGroup.tenant_uid.in_(also_in),
            ),
            User.user_type == "internal",
            User.status == "active",
            UserGroup.is_active.is_(True),
            AuthGroup.is_active.is_(True),
            AuthGroup.group_name == group_name,
        )
        .correlate(OnboardingCase)
        .exists()
    )


# The workflow's Sales review of Step 1 is a task for `bd.sales_ae` whose answers include the
# release. While one is open the case waits for Sales ("Start Onboarding").
_OPEN_TASK = ("open", "in_progress")

# The current values of a case that Sales may review: from Salesforce (`sales`) and from the
# lookups. Personal data and anything classified above internal never leaves the database.
_REVIEW_VALUES = text(
    """
    SELECT f.field_key, f.label, f.data_type, v.source, v.source_system,
           v.value_text, v.value_numeric, v.value_boolean, v.value_json
      FROM runtime.onboarding_case_value v
      JOIN config.data_field f ON f.uid = v.data_field_uid
     WHERE v.onboarding_case_uid = :case_uid
       AND v.is_current
       AND v.source IN ('sales', 'lookup')
       AND NOT f.is_pii
       AND f.sensitivity IN ('public', 'internal')
     ORDER BY v.source, f.label
    """
)

_LOOKUP_LABELS = {
    "npi": "NPI registry",
    "lexisnexis": "LexisNexis",
    "hibcc": "HIBCC",
}


def _shown(row: Mapping[str, Any]) -> str:
    """A value as text for the review table (no address or other JSON is flattened here: an
    object shows as its values joined)."""
    if row["value_text"] is not None:
        return str(row["value_text"])
    if row["value_numeric"] is not None:
        return f"{row['value_numeric']:,.0f}"
    if row["value_boolean"] is not None:
        return "Yes" if row["value_boolean"] else "No"
    value = row["value_json"]
    if isinstance(value, dict):
        return ", ".join(str(v) for v in value.values() if v not in (None, ""))
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return "" if value is None else str(value)


def build_release_review(rows: Iterable[Mapping[str, Any]]) -> ReleaseReview:
    """The Review & release table from a case's current values. Salesforce fields show as the
    opportunity's value; each lookup shows whether it found the customer, and one that did not
    is an issue Sales sees. The simulated lookups carry no values of their own to compare, so
    there is no field-by-field difference yet."""
    fields: list[ReleaseFieldRecord] = []
    issues: list[ReleaseIssueRecord] = []
    for row in rows:
        if row["source"] == "sales":
            shown = _shown(row)
            # Nothing third-party to set it against yet: shown as the opportunity has it, never
            # as a difference.
            fields.append(
                ReleaseFieldRecord(
                    label=row["label"],
                    opportunity=shown,
                    external=shown,
                    source="Salesforce only",
                )
            )
            continue
        answer = row["value_json"] if isinstance(row["value_json"], dict) else {}
        key = str(answer.get("system") or row["field_key"].removesuffix("_result"))
        name = _LOOKUP_LABELS.get(key, row["label"])
        found = answer.get("found") is True
        fields.append(
            ReleaseFieldRecord(
                label=name,
                opportunity="Submitted",
                external="Submitted" if found else "Not found",
                source=name,
            )
        )
        if not found:
            issues.append(
                ReleaseIssueRecord(
                    id=f"lookup-{key}",
                    field=name,
                    text=f"{name} did not find this customer.",
                )
            )
    return ReleaseReview(fields=fields, issues=issues)


_AWAITING_SALES_REVIEW = (
    select(Task.uid)
    .where(
        Task.onboarding_case_uid == OnboardingCase.uid,
        Task.for_role == SALES_REP_GROUP,
        Task.status.in_(_OPEN_TASK),
        # an answer of the task raises the release event (the JSON's structure, not its text)
        func.jsonb_path_exists(
            Task.answers,
            literal_column("'$[*] ? (@.event == $e)'::jsonpath"),
            func.jsonb_build_object("e", RELEASE_EVENT),
        ),
    )
    .correlate(OnboardingCase)
    .exists()
)

# The workflow has any open task for the Sales group (for example the mandatory-fields task): the
# case is Sales' to act on even though it is not yet ready to release.
_SALES_TASK_OPEN = (
    select(Task.uid)
    .where(
        Task.onboarding_case_uid == OnboardingCase.uid,
        Task.for_role == SALES_REP_GROUP,
        Task.status.in_(_OPEN_TASK),
    )
    .correlate(OnboardingCase)
    .exists()
)

# Who released the case: the person who answered the Sales review with its release. The database has
# no opportunity owner, so after the release this is the Sales AE who keeps the case in "Active".
_RELEASED_BY = (
    select(Task.completed_by)
    .where(
        Task.onboarding_case_uid == OnboardingCase.uid,
        Task.for_role == SALES_REP_GROUP,
        Task.status == "done",
        # the person chose the answer that raises the release event, whatever the workflow
        # names that answer
        func.jsonb_path_exists(
            Task.answers,
            literal_column("'$[*] ? (@.event == $e && @.status == $o)'::jsonpath"),
            func.jsonb_build_object("e", RELEASE_EVENT, "o", Task.outcome),
        ),
    )
    .correlate(OnboardingCase)
    .order_by(Task.completed_at.desc())
    .limit(1)
    .scalar_subquery()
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
    _AWAITING_SALES_REVIEW.label("awaiting_sales_review"),
    _SALES_TASK_OPEN.label("sales_task_open"),
    _RELEASED_BY.label("released_by"),
)


def _case_query() -> Select[Any]:
    """Every case that is not in the trash, with the customer practice's name."""
    return (
        select(*_CASE_COLUMNS)
        .join(Tenant, Tenant.uid == OnboardingCase.tenant_uid)
        .where(OnboardingCase.trashed_at.is_(None))
    )


def _status(raw: str, awaiting_sales_review: bool = False) -> CaseStatus:
    if awaiting_sales_review and raw == "active":
        return CaseStatus.ready_for_review
    if raw == "complete":
        return CaseStatus.complete
    # A cancelled case is closed through `archived` (CaseOutcome.cancelled, set in
    # `to_case_record`), not as a credit decline: mapping it to `declined` showed Sales a
    # "Credit declined" notice. active, on_hold, postponed and cancelled all stay `in_progress`.
    return CaseStatus.in_progress


def _sales_review(tasks: Sequence[TaskRecord]) -> tuple[TaskRecord, TaskAnswerDef] | None:
    """The open Sales review task and its release answer, when the case has one."""
    for t in tasks:
        if t.role != SALES_REP_GROUP:
            continue
        for a in t.answers:
            if a.event == RELEASE_EVENT:
                return t, a
    return None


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
    former_tenants: set[uuid.UUID] = field(default_factory=set)


def aggregate_staff(rows: Iterable[Mapping[str, Any]]) -> list[StaffRecord]:
    """One `StaffRecord` per person from their (user, group, tenant) rows, whatever the order.

    `assignable_tenant_uids` is every tenant where the person holds `onboarding.specialist`, so a
    person in several internal tenants is offered for the cases of each one the database guard of
    `assign_owner` accepts. `tenant_uid` is chosen deterministically: the first specialist tenant,
    else the first tenant, by uuid.

    A row with `active` false (a revoked assignment or an inactive group) gives no role and no
    tenant. A person with only such rows is still returned, with no roles, so a case they still
    own keeps showing their name.
    """
    people: dict[uuid.UUID, _Person] = {}
    for r in rows:
        person = people.setdefault(r["uid"], _Person(name=r["display_name"], email=r["email"]))
        if not r.get("active", True):
            person.former_tenants.add(r["tenant_uid"])
            continue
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
            tenant_uid=min(p.specialist_tenants or p.tenants or p.former_tenants),
            assignable_tenant_uids=frozenset(p.specialist_tenants),
            tenant_uids=frozenset(p.tenants or p.former_tenants),
        )
        for uid, p in sorted(people.items(), key=lambda item: (item[1].email.lower(), item[0]))
    ]


def to_case_record(r: Mapping[str, Any], today: date) -> CaseRecord:
    """A `runtime.onboarding_case` row (from `_case_query`) as the BFF's `CaseRecord`."""
    started_on = r["started_at"].astimezone(UTC).date()
    awaiting = bool(r.get("awaiting_sales_review", False))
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
        sales_rep_id=(
            str(r["created_by"]) if r["created_by_is_rep"] else _released_by(r.get("released_by"))
        ),
        status=_status(r["status"], awaiting),
        health=CaseHealth.on_track,
        go_live=None,
        days_in_queue=max((today - started_on).days, 0),
        stages={fn: 0 for fn in WorkFunction},
        waiting_party=WaitingOnParty.nobody,
        tenant_uid=r["owning_tenant_uid"],
        awaiting_sales_review=awaiting and r["status"] == "active",
        sales_task_open=bool(r.get("sales_task_open", False)) and r["status"] == "active",
        # A case a person ended (the workflow's `cancelled`) shows how it ended, not as declined.
        archived=CaseOutcome.cancelled if r["status"] == "cancelled" else None,
    )


def _released_by(raw: str | None) -> str | None:
    """The releaser, when the runner recorded a person (a user id) and not a name or a system."""
    parsed = _parse_uuid(raw) if raw else None
    return str(parsed) if parsed else None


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
        """Every active internal staff member who has or had a role, or only the one with this
        (lower-case) email. Only active assignments of active groups give roles."""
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
                            and_(UserGroup.is_active, AuthGroup.is_active).label("active"),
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

    async def assign_owner(
        self, case_id: str, owner_id: str, *, actor_id: str, assigner: TenantScope | None = None
    ) -> CaseRecord:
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
                _holds_group_in_owning_tenant(
                    owner_uid, ASSIGNABLE_GROUP, also_in=extra_pool_tenants(assigner)
                ),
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

    def __init__(self, runner: RunnerTasks | None = None) -> None:
        self._runner = runner or RunnerTasks()

    @staticmethod
    def _acting_as(actor_id: str) -> Acting:
        """The person making this change, as the request's context says: the runner is asked as
        them. No acting person, or another one than `actor_id`, is refused."""
        who = acting()
        if who is None or str(who.user_uid) != actor_id:
            log.warning("case_action_refused", reason="no_acting_person")
            raise CaseActionRefusedError("refused")
        return who

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        """Sales "Start Onboarding": answer the Step 1 Sales review task with its release answer.
        The workflow then launches Step 2 (the invitation, the shell account request)."""
        started = time.perf_counter()
        who = self._acting_as(actor_id)
        await self._case(case_id)
        review = _sales_review(await self._runner.tasks_of(who, case_id, status="open"))
        if review is None:
            log.warning("case_release_refused", case_id=case_id, reason="not_ready_for_review")
            raise CaseActionRefusedError("not_ready_for_review")
        task, answer = review
        await self._runner.answer(who, task.id, answer=answer.status)
        log.info(
            "case_release_answered",
            case_id=case_id,
            task_id=task.id,
            actor_id=actor_id,
            duration_ms=_ms(started),
        )
        return await self._case(case_id)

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
        release = None
        who = acting()
        # The values are customer data and are read by the case id alone, so the caller's scope is
        # checked here too, not only by the route: no acting person, or a case of a tenant they
        # do not see, gets no review.
        if (
            case.status is CaseStatus.ready_for_review
            and who is not None
            and tenant_scope(who.tenant_uids).allows(case.tenant_uid)
        ):
            release = await self._release_review(case_id)
        return CaseExtras(created_on=opened, release=release)

    async def _release_review(self, case_id: str) -> ReleaseReview:
        """The opportunity's shown fields and what each lookup answered, for Sales to review.
        Only fields that are not personal data and are classified public or internal; the
        values are customer data and are never logged."""
        case_uid = _parse_uuid(case_id)
        started = time.perf_counter()
        async with get_sessionmaker()() as db:
            rows = (await db.execute(_REVIEW_VALUES, {"case_uid": case_uid})).mappings().all()
        log.info(
            "release_review_read",
            case_id=str(case_uid),
            fields=len(rows),
            duration_ms=_ms(started),
        )
        return build_release_review(rows)

    async def task_cases(self, role: StaffRole) -> Collection[str]:
        who = acting()
        if who is None:
            return frozenset()
        return frozenset(
            t.case_id
            for t in await self._runner.open_tasks(who)
            if t.role == role.value and t.user_type == "internal"
        )

    async def visible_case_ids(self, case_id: str | None = None) -> Collection[str] | None:
        who = acting()
        if who is None:
            return frozenset()  # nobody signed in: no case, never "no filter"
        return frozenset(await self._runner.visible_cases(who, case_id))

    async def tasks(self, case_id: str) -> Sequence[TaskRecord]:
        await self._case(case_id)  # an unknown case has no Tasks page, not an empty one
        who = acting()
        if who is None:
            return ()
        # the runner has no "all" status: the two asks go out together
        done, open_ = await asyncio.gather(
            self._runner.tasks_of(who, case_id, status="done"),
            self._runner.tasks_of(who, case_id, status="open"),
        )
        return sorted([*done, *open_], key=lambda t: t.created_at)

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
        started = time.perf_counter()
        who = self._acting_as(actor_id)
        await self._case(case_id)
        # Only a task of this case that the person sees is theirs to answer (the runner checks it
        # again); anything else is "not found", as for a case.
        open_ = await self._runner.tasks_of(who, case_id, status="open")
        if not any(t.id == task_id for t in open_):
            raise CaseNotFoundError(task_id)
        done = await self._runner.answer(
            who, task_id, answer=answer, note=note, values=values, owner_id=owner_id
        )
        log.info(
            "case_task_answered_in_runner",
            case_id=case_id,
            task_id=task_id,
            actor_id=actor_id,
            duration_ms=_ms(started),
        )
        return done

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
