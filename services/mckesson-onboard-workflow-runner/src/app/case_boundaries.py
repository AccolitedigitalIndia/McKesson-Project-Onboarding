"""What the full case view shows about the edge of Step 1 (MPL-1067): changes made in Salesforce,
the status timeline, the Step 1 clock and the handoff.

Like ``case_detail`` it stores nothing and carries no personal data: a changed value is shown only
for a numeric or yes/no data field (a spend, a count), never for text, a code, a date or JSON
(names, emails, addresses); every other field shows its NAME, its version and when it changed.
The handoff lists the NAMES of what Step 1 gathered, not the values.

The clock is the one ``app.repository.step1_clock`` records. It is recorded only: it has no target,
so nothing here says whether the case is late.

The rules are pure functions (``clock_summary``, ``shown_value``) so they are tested without a
database.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config_client import current as current_catalog
from app.repository.step1_clock import CLOCK, RELEASED

# data field types whose value is shown (a number or a yes/no is not personal data)
SHOWN_TYPES = frozenset({"numeric", "boolean"})
# the source system of the opportunity: a value it wrote after version 1 is a change
SALESFORCE = "salesforce"

ClockState = Literal["not_started", "running", "paused", "stopped"]


class ValueChange(BaseModel):
    field: str
    version_no: int
    at: datetime
    source: str | None
    old_value: str | None = None  # only for a numeric or yes/no field
    new_value: str | None = None


class StatusStep(BaseModel):
    from_status: str | None
    to_status: str
    at: datetime


class ClockEvent(BaseModel):
    milestone: str
    effect: str
    at: datetime


class ClockDetail(BaseModel):
    clock: str = CLOCK
    state: ClockState = "not_started"
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    waited_seconds: int = 0  # time spent paused (on hold or postponed)
    active_seconds: int = 0  # time from start to stop (or now), without the waiting
    events: list[ClockEvent] = []


class Handoff(BaseModel):
    released_at: datetime | None
    fields: list[str]  # the data fields that have a value, by name
    identifiers: list[str]  # the kinds of number held (npi, hin)
    accounts: int


class CaseBoundaries(BaseModel):
    changes: list[ValueChange] = []
    status_history: list[StatusStep] = []
    clock: ClockDetail = ClockDetail()
    handoff: Handoff | None = None  # only once Sales released the case


# ---------------------------------------------------------------- pure rules
def shown_value(data_type: str, value: Any) -> str | None:
    """A value as text when its field is a number or a yes/no; None for every other kind."""
    if data_type not in SHOWN_TYPES or value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def clock_summary(events: Sequence[ClockEvent], now: datetime) -> ClockDetail:
    """The state of the Step 1 clock and the time it spent waiting, from its events in order.

    A pause counts until the next start (the resume) or the stop; one still open counts up to
    ``now``. The time before the clock's start and after its stop is not counted.
    """
    detail = ClockDetail(events=list(events))
    started: datetime | None = None
    paused_at: datetime | None = None
    waited = 0.0
    for e in events:
        if detail.stopped_at is not None:
            break  # nothing after the stop counts
        if e.effect == "start":
            if started is None:
                started = e.at
            elif paused_at is not None:
                waited += (e.at - paused_at).total_seconds()
                paused_at = None
        elif e.effect == "pause" and started is not None and paused_at is None:
            paused_at = e.at
        elif e.effect == "stop" and started is not None:
            if paused_at is not None:
                waited += (e.at - paused_at).total_seconds()
                paused_at = None
            detail.stopped_at = e.at
    if started is None:
        return detail
    end = detail.stopped_at or now
    if paused_at is not None:
        waited += (end - paused_at).total_seconds()
    detail.started_at = started
    detail.waited_seconds = max(0, round(waited))
    detail.active_seconds = max(0, round((end - started).total_seconds() - waited))
    if detail.stopped_at is not None:
        detail.state = "stopped"
    elif paused_at is not None:
        detail.state = "paused"
    else:
        detail.state = "running"
    return detail


# ---------------------------------------------------------------- the reads
async def value_changes(session: AsyncSession, case_uid: uuid.UUID) -> list[ValueChange]:
    """The values Salesforce changed after the case started, oldest first."""
    rows = (
        await session.execute(
            text(
                "SELECT v.data_field_uid, v.version_no, v.created_at, v.source, "
                "v.value_numeric, v.value_boolean, o.value_numeric, o.value_boolean "
                "FROM runtime.onboarding_case_value v "
                "LEFT JOIN runtime.onboarding_case_value o ON o.uid = v.supersedes_uid "
                "WHERE v.onboarding_case_uid = :c AND v.version_no > 1 "
                "AND v.source_system = :s AND v.onboarding_case_account_uid IS NULL "
                "ORDER BY v.created_at, v.version_no"
            ),
            {"c": case_uid, "s": SALESFORCE},
        )
    ).all()
    fields = await current_catalog().data_fields_by_uid({r[0] for r in rows}) if rows else {}
    out: list[ValueChange] = []
    for field_uid, version_no, at, source, new_num, new_bool, old_num, old_bool in rows:
        info = fields.get(field_uid)
        if info is None:
            continue
        new = new_num if new_num is not None else new_bool
        old = old_num if old_num is not None else old_bool
        out.append(
            ValueChange(
                field=info.key,
                version_no=version_no,
                at=at,
                source=source,
                new_value=shown_value(info.data_type, new),
                old_value=shown_value(info.data_type, old),
            )
        )
    return out


async def status_history(session: AsyncSession, case_uid: uuid.UUID) -> list[StatusStep]:
    rows = (
        await session.execute(
            text(
                "SELECT from_status, to_status, changed_at "
                "FROM runtime.onboarding_status_history WHERE onboarding_case_uid = :c "
                "ORDER BY changed_at, created_at"
            ),
            {"c": case_uid},
        )
    ).all()
    return [StatusStep(from_status=r[0], to_status=r[1], at=r[2]) for r in rows]


async def clock_events(session: AsyncSession, case_uid: uuid.UUID) -> list[ClockEvent]:
    rows = (
        await session.execute(
            text(
                "SELECT sla_milestone_uid, effect, occurred_at FROM runtime.sla_clock_event "
                "WHERE onboarding_case_uid = :c ORDER BY occurred_at, created_at"
            ),
            {"c": case_uid},
        )
    ).all()
    known = await current_catalog().sla_milestones_by_uid({r[0] for r in rows}) if rows else {}
    return [
        ClockEvent(milestone=known[r[0]].key, effect=r[1], at=r[2])
        for r in rows
        if r[0] in known and known[r[0]].clock_key == CLOCK
    ]


async def handoff(
    session: AsyncSession, case_uid: uuid.UUID, tenant_uid: uuid.UUID, released_at: datetime | None
) -> Handoff:
    field_uids = (
        await session.execute(
            text(
                "SELECT DISTINCT data_field_uid FROM runtime.onboarding_case_value "
                "WHERE onboarding_case_uid = :c AND is_current"
            ),
            {"c": case_uid},
        )
    ).scalars()
    found = await current_catalog().data_fields_by_uid(set(field_uids))
    fields = sorted(f.key for f in found.values())
    kinds = (
        await session.execute(
            text("SELECT DISTINCT id_type FROM runtime.tenant_id WHERE tenant_uid = :t ORDER BY 1"),
            {"t": tenant_uid},
        )
    ).scalars()
    accounts = (
        await session.execute(
            text(
                "SELECT count(*) FROM runtime.onboarding_case_account "
                "WHERE onboarding_case_uid = :c"
            ),
            {"c": case_uid},
        )
    ).scalar_one()
    return Handoff(
        released_at=released_at, fields=fields, identifiers=list(kinds), accounts=accounts
    )


async def build_boundaries(
    session: AsyncSession, case_uid: uuid.UUID, tenant_uid: uuid.UUID, *, released: bool
) -> CaseBoundaries:
    events = await clock_events(session, case_uid)
    clock = clock_summary(events, datetime.now(UTC))
    released_at = next((e.at for e in events if e.milestone == RELEASED), None)
    return CaseBoundaries(
        changes=await value_changes(session, case_uid),
        status_history=await status_history(session, case_uid),
        clock=clock,
        handoff=await handoff(session, case_uid, tenant_uid, released_at) if released else None,
    )
