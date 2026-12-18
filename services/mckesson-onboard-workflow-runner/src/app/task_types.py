"""Task types: how long a department task may wait for an assignee, and the alert when it waits.

A task type (``config.task_type``) belongs to one department and is found when a task is created,
from the task's role and title (``match_title`` is an SQL LIKE pattern; the longest matching pattern
wins). The department team lead is alerted when the task is still unassigned after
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
import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from mckesson_db.departments import DEPARTMENTS, department_of
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from workflow_engine.clock import add_working_time
from workflow_engine.snapshot.models import Calendar

log = get_logger(__name__)
SYSTEM = uuid.UUID(int=(1 << 128) - 1)
CALENDAR = "mckesson_business"
SLA_DEPARTMENTS = tuple(d for d in DEPARTMENTS if d != "onboarding")

_COLUMNS = (
    "code, name, department, match_title, assign_within_minutes, repeat_every_minutes, "
    "business_hours_only, enabled"
)


@dataclass(frozen=True)
class TaskType:
    code: str
    name: str
    department: str
    match_title: str | None
    assign_within_minutes: int
    repeat_every_minutes: int
    business_hours_only: bool
    enabled: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "department": self.department,
            "match_title": self.match_title,
            "assign_within_minutes": self.assign_within_minutes,
            "repeat_every_minutes": self.repeat_every_minutes,
            "business_hours_only": self.business_hours_only,
            "enabled": self.enabled,
        }


class TaskTypeRepository:
    def __init__(self, session: AsyncSession, actor: uuid.UUID | str = SYSTEM) -> None:
        self.session = session
        self.actor = str(actor)

    async def resolve(self, role: str, title: str) -> str | None:
        """The code of the type of a new internal task, or None (no department, or no match)."""
        department = department_of(role)
        if department not in SLA_DEPARTMENTS:
            return None
        row = (
            await self.session.execute(
                text(
                    "SELECT code FROM config.task_type WHERE enabled AND department = :d "
                    "AND (match_title IS NULL OR :t LIKE match_title) "
                    "ORDER BY length(coalesce(match_title, '')) DESC, code LIMIT 1"
                ),
                {"d": department, "t": title},
            )
        ).first()
        return None if row is None else str(row[0])

    async def all(self) -> list[TaskType]:
        rows = await self.session.execute(
            text(f"SELECT {_COLUMNS} FROM config.task_type ORDER BY department, code")
        )
        return [TaskType(*r) for r in rows]

    async def put(self, value: TaskType) -> bool:
        """Create or replace a type. True if it was created."""
        existed = (
            await self.session.execute(
                text("SELECT 1 FROM config.task_type WHERE code = :c"), {"c": value.code}
            )
        ).first()
        await self.session.execute(
            text(
                "INSERT INTO config.task_type (created_by, updated_by, code, name, department, "
                "match_title, assign_within_minutes, repeat_every_minutes, business_hours_only, "
                "enabled) VALUES (:a, :a, :code, :name, :department, :match_title, :assign_within, "
                ":repeat, :business, :enabled) ON CONFLICT (code) DO UPDATE SET name = :name, "
                "department = :department, match_title = :match_title, "
                "assign_within_minutes = :assign_within, repeat_every_minutes = :repeat, "
                "business_hours_only = :business, enabled = :enabled, updated_by = :a, "
                "updated_at = now()"
            ),
            {
                "a": self.actor,
                "code": value.code,
                "name": value.name,
                "department": value.department,
                "match_title": value.match_title,
                "assign_within": value.assign_within_minutes,
                "repeat": value.repeat_every_minutes,
                "business": value.business_hours_only,
                "enabled": value.enabled,
            },
        )
        await self.session.execute(
            text(
                "INSERT INTO config.config_change_log (created_by, table_name, row_uid, action, "
                "new_values, txn_id) SELECT :a, 'task_type', uid, :x, CAST(:n AS jsonb), "
                "txid_current() FROM config.task_type WHERE code = :c"
            ),
            {
                "a": self.actor,
                "x": "update" if existed else "insert",
                "n": json.dumps(value.as_dict()),
                "c": value.code,
            },
        )
        return existed is None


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
        raw = (
            await self.session.execute(
                text(
                    "SELECT jsonb_build_object('calendar', cal.calendar_key, "
                    "'time_zone', cal.time_zone, 'working_periods', "
                    "(SELECT coalesce(jsonb_agg(jsonb_build_object('weekday', wp.weekday, "
                    "'opens', wp.opens::text, 'closes', wp.closes::text) "
                    "ORDER BY wp.weekday, wp.opens), '[]'::jsonb) "
                    "FROM config.calendar_working_period wp WHERE wp.calendar_uid = cal.uid), "
                    "'holidays', (SELECT coalesce(jsonb_agg(jsonb_build_object('date', "
                    "h.holiday_date, 'opens', h.opens::text, 'closes', h.closes::text, "
                    "'name', h.name) ORDER BY h.holiday_date), '[]'::jsonb) "
                    "FROM config.calendar_holiday h WHERE h.calendar_uid = cal.uid)) "
                    "FROM config.calendar cal WHERE cal.calendar_key = :k"
                ),
                {"k": CALENDAR},
            )
        ).scalar_one_or_none()
        if raw is None:
            return None
        return Calendar.model_validate(raw if isinstance(raw, dict) else json.loads(raw))

    async def raise_due(self, now: datetime) -> int:
        """Alert the lead of every open, unassigned task that waited too long. Returns how many."""
        rows = (
            await self.session.execute(
                text(
                    "SELECT t.uid, coalesce(t.unassigned_since, t.created_at), "
                    "t.unassigned_alert_at, "
                    "t.unassigned_alert_count, "
                    "k.code, k.name, k.department, k.match_title, k.assign_within_minutes, "
                    "k.repeat_every_minutes, k.business_hours_only, k.enabled "
                    "FROM runtime.task t JOIN config.task_type k ON k.code = t.task_type "
                    "WHERE k.enabled AND t.for_user_uid IS NULL AND t.for_user_type = 'internal' "
                    "AND t.status IN ('open', 'in_progress') "
                    # rows another replica is sweeping are skipped, so a task is alerted once
                    "FOR UPDATE OF t SKIP LOCKED"
                )
            )
        ).all()
        if not rows:
            return 0
        try:
            calendar = await self._calendar()
        except Exception:
            # a bad calendar or holiday row must not stop every alert: count in wall time
            log.exception("assignment_calendar_unreadable", calendar=CALENDAR)
            calendar = None
        raised = 0
        for r in rows:
            kind = TaskType(*r[4:])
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
        ``POST /tasks/{id}/assign`` makes). Round-robin tasks are left alone. Returns how many."""
        rows = (
            await self.session.execute(
                text(
                    "UPDATE runtime.task t SET for_user_uid = NULL, lead_assigned = false, "
                    "unassigned_since = now(), "
                    "unassigned_alert_at = NULL, unassigned_alert_count = 0, updated_by = :sys "
                    "WHERE t.for_user_uid IS NOT NULL AND t.lead_assigned "
                    "AND t.status IN ('open', 'in_progress') "
                    "AND t.for_user_type = 'internal' AND NOT EXISTS ("
                    'SELECT 1 FROM onboard."user" u '
                    "JOIN onboard.user_group ug ON ug.user_uid = u.uid "
                    "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
                    "JOIN onboard.user_tenant ut ON ut.user_uid = u.uid "
                    "AND ut.tenant_uid = (SELECT c.owning_tenant_uid "
                    "FROM runtime.onboarding_case c WHERE c.uid = t.onboarding_case_uid) "
                    "WHERE u.uid = t.for_user_uid AND u.status = 'active' "
                    "AND u.user_type = 'internal' AND g.is_active "
                    "AND g.group_name = split_part(t.for_role, '.', 1) || '.specialist') "
                    "AND split_part(t.for_role, '.', 1) = ANY(CAST(:depts AS text[])) "
                    "RETURNING t.uid, split_part(t.for_role, '.', 1)"
                ),
                {"sys": SYSTEM, "depts": list(SLA_DEPARTMENTS)},
            )
        ).all()
        for uid, department in rows:
            log.info("task_unassigned_on_user_change", task_id=str(uid), department=department)
        return len(rows)


async def sweep(sessions: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    """One pass: (alerts raised, tasks put back in the lead's queue). Commits."""
    started = time.perf_counter()
    async with sessions() as session:
        alerts = AssignmentAlerts(session)
        released = await alerts.release_orphans()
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
