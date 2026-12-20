"""The alert when a department task waits too long for an assignee.

A task type (``config.task_type``, owned by the configurator-service: the runner reads it through
``app.config_client``) belongs to one department and is found when a task is created, from the
task's role and title. The department team lead is alerted when the task is still unassigned after
``assign_within_minutes``, and again every ``repeat_every_minutes``, until it is assigned. With
``business_hours_only`` both are counted in the working time of the ``mckesson_business`` calendar.

``sweep`` runs on a timer in the worker (``ASSIGNMENT_ALERT_SECONDS``). It also puts
a task back in the lead's queue when its assignee has been disabled or no longer holds the
department's specialist role. The alert is a mark on the task (``unassigned_alert_at`` and
``unassigned_alert_count``, shown to the lead in the task list) and one log line; nothing logs a
title or a name, only ids.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from mckesson_db.departments import DEPARTMENTS
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from workflow_engine.clock import add_working_time
from workflow_engine.snapshot.models import Calendar

from app.config_client import TaskTypeInfo
from app.config_client import current as current_catalog
from app.identity import IdentityUnavailable
from app.identity import current as current_identity

log = get_logger(__name__)
SYSTEM = uuid.UUID(int=(1 << 128) - 1)
CALENDAR = "mckesson_business"
SLA_DEPARTMENTS = tuple(d for d in DEPARTMENTS if d != "onboarding")

TaskType = TaskTypeInfo  # the type as the configurator-service answers it


def next_alert_at(
    waiting_since: datetime,
    last_alert_at: datetime | None,
    kind: TaskType,
    calendar: Calendar | None,
) -> datetime:
    """When the lead is next alerted about a task: ``assign_within`` after it began waiting for an
    assignee (created, or last put back in the lead's queue), then ``repeat_every`` after each
    alert. In working time when the type asks for it (and a calendar exists), else in wall time."""
    start, minutes = (
        (waiting_since, kind.assign_within_minutes)
        if last_alert_at is None
        else (last_alert_at, kind.repeat_every_minutes)
    )
    delta = timedelta(minutes=minutes)
    if kind.business_hours_only and calendar is not None:
        return add_working_time(start, delta, calendar)
    return start + delta


class AssignmentAlerts:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _calendar(self) -> Calendar | None:
        raw = await current_catalog().calendar(CALENDAR)
        return None if raw is None else Calendar.model_validate(raw)

    async def raise_due(self, now: datetime) -> int:
        """Alert the lead of every open, unassigned task that waited too long. Returns how many."""
        # the configuration is read before any row is locked: no call is made while a lock is held
        kinds = {k.code: k for k in await current_catalog().task_types() if k.enabled}
        if not kinds:
            return 0
        calendar: Calendar | None = None
        if any(k.business_hours_only for k in kinds.values()):
            try:
                calendar = await self._calendar()
            except Exception:
                # a bad calendar or holiday row must not stop every alert: count in wall time
                log.exception("assignment_calendar_unreadable", calendar=CALENDAR)
        rows = (
            await self.session.execute(
                text(
                    "SELECT t.uid, coalesce(t.unassigned_since, t.created_at), "
                    "t.unassigned_alert_at, t.unassigned_alert_count, t.task_type "
                    "FROM runtime.task t "
                    "WHERE t.task_type = ANY(CAST(:codes AS text[])) AND t.for_user_uid IS NULL "
                    "AND t.for_user_type = 'internal' "
                    "AND t.status IN ('open', 'in_progress') "
                    # rows another replica is sweeping are skipped, so a task is alerted once
                    "FOR UPDATE OF t SKIP LOCKED"
                ),
                {"codes": list(kinds)},
            )
        ).all()
        raised = 0
        for r in rows:
            kind = kinds[r[4]]
            try:
                if next_alert_at(r[1], r[2], kind, calendar) > now:
                    continue
            except Exception:
                log.exception("task_alert_time_failed", task_id=str(r[0]), task_type=kind.code)
                continue
            await self.session.execute(
                text(
                    "UPDATE runtime.task SET unassigned_alert_at = :now, "
                    "unassigned_alert_count = unassigned_alert_count + 1, updated_by = :sys "
                    "WHERE uid = :t"
                ),
                {"now": now, "sys": SYSTEM, "t": r[0]},
            )
            raised += 1
            log.info(
                "task_unassigned_alert_raised",
                task_id=str(r[0]),
                task_type=kind.code,
                department=kind.department,
                alert_count=int(r[3]) + 1,
            )
        return raised

    async def release_orphans(self) -> int:
        """Put back in the lead's queue each open task a lead gave to a person who is disabled, or
        who no longer holds the department's specialist role in the case's tenant (the check
        ``POST /tasks/{id}/assign`` makes). Round-robin tasks are left alone. Returns how many.

        Who holds the role is the user-service's to say (``role_members``): it is asked once for
        each department and tenant, before the tasks are changed."""
        rows = (
            await self.session.execute(
                text(
                    "SELECT t.uid, t.for_user_uid, split_part(t.for_role, '.', 1), "
                    "c.owning_tenant_uid "
                    "FROM runtime.task t JOIN runtime.onboarding_case c "
                    "ON c.uid = t.onboarding_case_uid "
                    "WHERE t.for_user_uid IS NOT NULL AND t.lead_assigned "
                    "AND t.status IN ('open', 'in_progress') "
                    "AND t.for_user_type = 'internal' "
                    "AND split_part(t.for_role, '.', 1) = ANY(CAST(:depts AS text[]))"
                ),
                {"depts": list(SLA_DEPARTMENTS)},
            )
        ).all()
        if not rows:
            return 0
        wanted: dict[tuple[str, uuid.UUID], list[tuple[uuid.UUID, uuid.UUID]]] = defaultdict(list)
        for uid, user, department, tenant in rows:
            wanted[(department, tenant)].append((uid, user))
        released = 0
        for (department, tenant), tasks in wanted.items():
            members = {
                m.user_uid
                for m in await current_identity().role_members(f"{department}.specialist", [tenant])
            }
            for uid, user in tasks:
                if user in members:
                    continue
                result = await self.session.execute(
                    text(
                        "UPDATE runtime.task SET for_user_uid = NULL, lead_assigned = false, "
                        "unassigned_since = now(), "
                        "unassigned_alert_at = NULL, unassigned_alert_count = 0, updated_by = :sys "
                        # still the same person: a lead who reassigned meanwhile is not undone
                        "WHERE uid = :t AND for_user_uid = :u AND lead_assigned "
                        "AND status IN ('open', 'in_progress')"
                    ),
                    {"sys": SYSTEM, "t": uid, "u": user},
                )
                if result.rowcount:  # type: ignore[attr-defined]
                    released += 1
                    log.info(
                        "task_unassigned_on_user_change", task_id=str(uid), department=department
                    )
        return released


async def sweep(sessions: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    """One pass: (alerts raised, tasks put back in the lead's queue). Commits."""
    started = time.perf_counter()
    async with sessions() as session:
        alerts = AssignmentAlerts(session)
        try:
            released = await alerts.release_orphans()
        except IdentityUnavailable:
            # the user-service is down: nobody is put back this turn, the alerts still go out
            await session.rollback()
            released = 0
            log.warning("assignment_release_skipped", reason="user_service_unavailable")
        await session.commit()  # the release stands even if the alerts below fail
        raised = await alerts.raise_due(datetime.now(UTC))
        await session.commit()
    if raised or released:
        log.info(
            "assignment_sweep_done",
            alerts_raised=raised,
            tasks_released=released,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
    return raised, released


async def run_assignment_alerts(
    sessions: async_sessionmaker[AsyncSession], stop: asyncio.Event, every_seconds: float
) -> None:
    """The timer loop of the worker: a sweep every ``every_seconds`` until ``stop`` is set. A failed
    sweep is logged and tried again on the next turn."""
    while not stop.is_set():
        try:
            await sweep(sessions)
        except Exception:
            log.exception("assignment_sweep_failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every_seconds)
