"""The Step 1 clock (MPL-1067 AC6): start, pause, resume and stop are recorded on the case.

The clock ``step1_time`` runs from the start of Step 1 (S01) to the release by Sales. A case put on
hold or postponed pauses it, and the resume starts it again, so the time spent waiting stays
visible: ``waited_seconds`` adds up each pause to the next start. It is recorded only. The clock has
no target, so it schedules no warning or breach, and no SLA status is shown (Release 1).

The rows are ``runtime.sla_clock_event`` rows on the milestones that migration CLOCK_0001 adds. A
repeat changes nothing (``idempotency_key``). A milestone that is not defined records nothing, so a
database without the migration behaves as before.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config_client import current as current_catalog

log = get_logger(__name__)

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
CLOCK = "step1_time"
STEP = "S01"
STARTED, PAUSED, RESUMED, RELEASED, CANCELLED = (
    "step1_started",
    "step1_paused",
    "step1_resumed",
    "step1_released",
    "step1_cancelled",
)
EFFECT = {
    STARTED: "start",
    PAUSED: "pause",
    RESUMED: "start",
    RELEASED: "stop",
    CANCELLED: "stop",
}
# the least step between two events of a case's clock (the database keeps microseconds)
_TICK = timedelta(microseconds=1)
# the statuses in which a case waits and the clock is paused
PAUSING = ("on_hold", "postponed")


class Step1Clock:
    """Writes the Step 1 clock of one case, in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        milestone: str,
        *,
        key: str,
        at: datetime | None = None,
        step_instance_uid: uuid.UUID | None = None,
    ) -> bool:
        """Record one milestone. False when it was a repeat or the milestone is not defined."""
        found = await current_catalog().sla_milestones_by_key(milestone)
        if found is None:
            log.warning("step1_clock_milestone_missing", milestone=milestone)
            return False
        # One order for the clock: an event is always LATER than the latest one already recorded
        # (by a microsecond at least). A start stamped by the evaluation (``evaluated_at``) and a
        # pause stamped now cannot be read back in the wrong order (a pause before its start is
        # ignored by the summary), and two events written in one transaction never tie on
        # ``occurred_at`` (``created_at`` is the transaction's ``now()``, the same for both).
        at = at or datetime.now(UTC)
        _, latest = await self._latest(case_uid)
        if latest is not None and at <= latest:
            at = latest + _TICK
        saved = await self.session.execute(
            text(
                "INSERT INTO runtime.sla_clock_event (created_by, tenant_uid, "
                "onboarding_case_uid, sla_milestone_uid, workflow_step_instance_uid, effect, "
                "occurred_at, idempotency_key) "
                "VALUES (:sys, :t, :c, :m, :i, :effect, :at, :key) "
                "ON CONFLICT (idempotency_key) DO NOTHING RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "m": found.uid,
                "i": step_instance_uid,
                "effect": EFFECT[milestone],
                "at": at,
                "key": f"{case_uid}:step1:{key}",
            },
        )
        done = saved.first() is not None
        if done:
            log.info(
                "step1_clock_recorded",
                onboarding_case_uid=str(case_uid),
                milestone=milestone,
                effect=EFFECT[milestone],
            )
        return done

    async def _latest(self, case_uid: uuid.UUID) -> tuple[str | None, datetime | None]:
        """The latest Step 1 milestone of the case and when it occurred: (None, None) when the
        clock never started."""
        rows = (
            await self.session.execute(
                text(
                    "SELECT sla_milestone_uid, occurred_at FROM runtime.sla_clock_event "
                    "WHERE onboarding_case_uid = :c ORDER BY occurred_at DESC, created_at DESC"
                ),
                {"c": case_uid},
            )
        ).all()
        if not rows:
            return None, None
        known = await current_catalog().sla_milestones_by_uid({r[0] for r in rows})
        for uid, occurred_at in rows:
            found = known.get(uid)
            if found is not None and found.clock_key == CLOCK:
                return found.key, occurred_at
        return None, None

    async def last_milestone(self, case_uid: uuid.UUID) -> str | None:
        """The latest Step 1 milestone of the case, or None when the clock never started."""
        return (await self._latest(case_uid))[0]

    async def _count(self, case_uid: uuid.UUID, milestone: str) -> int:
        """How many times the case recorded this milestone (the first of a pause is number 1)."""
        found = await current_catalog().sla_milestones_by_key(milestone)
        if found is None:
            return 0
        return int(
            (
                await self.session.execute(
                    text(
                        "SELECT count(*) FROM runtime.sla_clock_event "
                        "WHERE onboarding_case_uid = :c AND sla_milestone_uid = :m"
                    ),
                    {"c": case_uid, "m": found.uid},
                )
            ).scalar_one()
        )

    async def step_moved(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        status: str,
        at: datetime,
        step_instance_uid: uuid.UUID | None,
    ) -> None:
        """S01 started (the clock starts, once) or is done (Sales released: the clock stops)."""
        if status == "started":
            started = await self.record(
                case_uid,
                tenant_uid,
                STARTED,
                key="start",
                at=at,
                step_instance_uid=step_instance_uid,
            )
            if started and await self._case_status(case_uid) in PAUSING:
                # on hold or postponed before Step 1 began: the clock starts paused, so the wait
                # is not counted as active time
                await self._pause(case_uid, tenant_uid, at)
        elif status == "done":
            await self.record(
                case_uid,
                tenant_uid,
                RELEASED,
                key="stop",
                at=at,
                step_instance_uid=step_instance_uid,
            )

    async def _case_status(self, case_uid: uuid.UUID) -> str | None:
        return (
            await self.session.execute(
                text("SELECT status FROM runtime.onboarding_case WHERE uid = :c"), {"c": case_uid}
            )
        ).scalar_one_or_none()

    async def _pause(self, case_uid: uuid.UUID, tenant_uid: uuid.UUID, at: datetime) -> bool:
        # the key counts the pauses, not the time: two writers that saw the same state make the
        # same key, and the unique key keeps one
        number = await self._count(case_uid, PAUSED) + 1
        return await self.record(case_uid, tenant_uid, PAUSED, key=f"pause:{number}", at=at)

    async def status_moved(
        self, case_uid: uuid.UUID, tenant_uid: uuid.UUID, previous: str, status: str
    ) -> None:
        """A hold or postponement pauses a running clock; a resume starts a paused one again; a
        cancel stops a clock that has not stopped."""
        last = await self.last_milestone(case_uid)
        now = datetime.now(UTC)
        if status in PAUSING and last in (STARTED, RESUMED):
            await self._pause(case_uid, tenant_uid, now)
        elif status == "active" and previous in PAUSING and last == PAUSED:
            number = await self._count(case_uid, RESUMED) + 1
            await self.record(case_uid, tenant_uid, RESUMED, key=f"resume:{number}", at=now)
        elif status == "cancelled" and last in (STARTED, RESUMED, PAUSED):
            # a cancelled case ends its clock; one already released has stopped it
            await self.record(case_uid, tenant_uid, CANCELLED, key="cancel", at=now)
