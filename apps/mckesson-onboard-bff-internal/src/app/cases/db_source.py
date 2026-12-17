"""`CaseSource` backed by the portal database, through the shared `mckesson_db` models.

Selected with `CASE_SOURCE=db`. Reads cases from `runtime.onboarding_case` and staff from
`onboard.user` / `user_group` / `auth_group`. Assign writes `owner_user_uid` with one conditional
UPDATE. Release is still refused (`not_supported`) until the workflow owns it. Fields the database
does not hold yet take neutral values (no made-up estimates): priority `standard`, estimated value
0, no blocker, no issues, no team progress.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

from app.cases.records import CaseRecord, IncomingRecord, StaffRecord
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, StaffNotFoundError
from app.db.engine import get_sessionmaker
from mckesson_db.models import AuthGroup, OnboardingCase, Task, Tenant, User, UserGroup
from mckesson_db.models.runtime import TASK_OPEN_STATUSES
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
ASSIGNABLE_GROUP = "onboarding.specialist"

_CASE_COLUMNS = (
    OnboardingCase.uid,
    OnboardingCase.opportunity_id,
    OnboardingCase.status,
    OnboardingCase.started_at,
    OnboardingCase.owner_user_uid,
    OnboardingCase.created_by,
    OnboardingCase.owning_tenant_uid,
    Tenant.name.label("practice"),
)


def _case_query() -> Select:
    """Every case that is not in the trash, with the customer practice's name."""
    return (
        select(*_CASE_COLUMNS)
        .join(Tenant, Tenant.uid == OnboardingCase.tenant_uid)
        .where(OnboardingCase.trashed_at.is_(None))
    )


async def _open_task_counts(
    db: AsyncSession, case_uid: uuid.UUID | None = None
) -> dict[uuid.UUID, int]:
    """Open tasks per case (status open or in_progress), for every case or for one."""
    query = (
        select(Task.onboarding_case_uid, func.count(Task.uid))
        .where(Task.status.in_(TASK_OPEN_STATUSES))
        .group_by(Task.onboarding_case_uid)
    )
    if case_uid is not None:
        query = query.where(Task.onboarding_case_uid == case_uid)
    return {uid: n for uid, n in (await db.execute(query)).all()}


def _status(raw: str) -> CaseStatus:
    if raw == "complete":
        return CaseStatus.complete
    if raw == "cancelled":
        return CaseStatus.declined
    # active, on_hold and postponed all count as in onboarding until the workflow says more.
    return CaseStatus.in_progress


def _staff_roles(names: Sequence[str]) -> tuple[StaffRole, ...]:
    valid = {r.value for r in StaffRole}
    return tuple(StaffRole(n) for n in dict.fromkeys(names) if n in valid)


def _uuid_or_not_found(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError):
        raise CaseNotFoundError(raw) from None


def _uuid_or_refused(raw: str, reason: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError):
        raise CaseActionRefusedError(reason) from None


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
        raise CaseNotFoundError(str(case_uid))
    if row.status not in LIVE_STATUSES:
        return "not_live"
    return "unknown_assignee"


class DbCaseSource:
    name = "db"

    async def _staff_rows(self) -> list[StaffRecord]:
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
                        .order_by(User.email)
                    )
                )
                .mappings()
                .all()
            )
        people: dict[uuid.UUID, dict[str, object]] = {}
        for r in rows:
            person = people.setdefault(
                r["uid"],
                {
                    "name": r["display_name"],
                    "email": r["email"],
                    "groups": [],
                    "tenant": r["tenant_uid"],
                },
            )
            person["groups"].append(r["group_name"])  # type: ignore[attr-defined]
        log.info(
            "case_staff_read",
            staff_count=len(people),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return [
            StaffRecord(
                id=str(uid),
                name=str(p["name"]),
                email=str(p["email"]),
                roles=_staff_roles(p["groups"]),  # type: ignore[arg-type]
                tenant_uid=p["tenant"],  # type: ignore[arg-type]
            )
            for uid, p in people.items()
        ]

    async def staff(self) -> Sequence[StaffRecord]:
        return await self._staff_rows()

    async def cases(self) -> Sequence[CaseRecord]:
        started = time.perf_counter()
        async with get_sessionmaker()() as db:
            rows = (
                (await db.execute(_case_query().order_by(OnboardingCase.started_at)))
                .mappings()
                .all()
            )
            open_tasks = await _open_task_counts(db)
        today = datetime.now(UTC).date()
        cases = [self._case(r, today, open_tasks.get(r["uid"], 0)) for r in rows]
        log.info(
            "case_list_read",
            case_count=len(cases),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return cases

    @staticmethod
    def _case(r: object, today: date, open_tasks: int = 0) -> CaseRecord:
        started_on = r["started_at"].astimezone(UTC).date()  # type: ignore[index]
        return CaseRecord(
            id=str(r["uid"]),  # type: ignore[index]
            number=r["opportunity_id"],  # type: ignore[index]
            practice=r["practice"],  # type: ignore[index]
            specialty="",
            priority=CasePriority.standard,
            estimated_value=0.0,
            owner_id=str(r["owner_user_uid"]) if r["owner_user_uid"] else None,  # type: ignore[index]
            sales_rep_id=str(r["created_by"]),  # type: ignore[index]
            status=_status(r["status"]),  # type: ignore[index]
            health=CaseHealth.on_track,
            go_live=started_on,
            days_in_queue=max((today - started_on).days, 0),
            stages={fn: 0 for fn in WorkFunction},
            waiting_party=WaitingOnParty.nobody,
            tenant_uid=r["owning_tenant_uid"],  # type: ignore[index]
            open_tasks=open_tasks,
        )

    async def incoming(self) -> Sequence[IncomingRecord]:
        return []

    async def last_synced_at(self) -> datetime | None:
        # No external sync yet: the read is live, so "now" is the honest answer.
        return datetime.now(UTC)

    async def identify(self, *, role: StaffRole, email: str) -> StaffRecord:
        wanted = email.strip().lower()
        for person in await self._staff_rows():
            if person.email.lower() == wanted and role in person.roles:
                return person
        raise StaffNotFoundError(role.value)

    async def assign_owner(self, case_id: str, owner_id: str, *, actor_id: str) -> CaseRecord:
        started = time.perf_counter()
        case_uid = _uuid_or_not_found(case_id)
        owner_uid = _uuid_or_refused(owner_id, "unknown_assignee")
        actor_uid = _uuid_or_refused(actor_id, "refused")
        # The owner must be an active internal user with the onboarding.specialist group in the
        # tenant that owns the case. Checked inside the same UPDATE as the write.
        owner_is_specialist = (
            select(UserGroup.uid)
            .join(AuthGroup, AuthGroup.uid == UserGroup.group_uid)
            .join(User, User.uid == UserGroup.user_uid)
            .where(
                UserGroup.user_uid == owner_uid,
                UserGroup.tenant_uid == OnboardingCase.owning_tenant_uid,
                User.user_type == "internal",
                User.status == "active",
                AuthGroup.group_name == ASSIGNABLE_GROUP,
            )
            .correlate(OnboardingCase)
            .exists()
        )
        assign = (
            update(OnboardingCase)
            .where(
                OnboardingCase.uid == case_uid,
                OnboardingCase.trashed_at.is_(None),
                OnboardingCase.status.in_(LIVE_STATUSES),
                owner_is_specialist,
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
                open_tasks = (await _open_task_counts(db, case_uid)).get(case_uid, 0)
                await db.commit()
                log.info(
                    "case_owner_assigned",
                    case_id=case_id,
                    owner_id=owner_id,
                    actor_id=actor_id,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                )
                return self._case(row, datetime.now(UTC).date(), open_tasks)
            await db.rollback()
            # Nothing changed: find out which precondition failed, for the caller.
            reason = await _refusal_reason(db, case_uid)
        log.warning(
            "case_assign_refused",
            case_id=case_id,
            owner_id=owner_id,
            actor_id=actor_id,
            reason=reason,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        raise CaseActionRefusedError(reason)

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        log.warning("db_case_action_not_supported", action="release")
        raise CaseActionRefusedError("not_supported")
