"""Task types: how long a department task may wait for an assignee, and the alert when it waits.

A task type (``config.task_type``) belongs to one department and is found when a task is created,
from the task's role and title (``match_title`` is an SQL LIKE pattern; the longest matching pattern
wins). The department team lead is alerted when the task is still unassigned after
``assign_within_minutes``, and again every ``repeat_every_minutes``, until it is assigned. With
``business_hours_only`` both are counted in the working time of the ``mckesson_business`` calendar.

This module is the configuration side (the configurator-service owns ``config``): reading, finding
a type for a task, and changing a type. The alerts themselves are the workflow runner's (it owns the
tasks): it reads the types and the calendar through ``GET /task-types`` and
``GET /calendars/{key}``.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from mckesson_db.departments import DEPARTMENTS, department_of
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import SYSTEM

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
