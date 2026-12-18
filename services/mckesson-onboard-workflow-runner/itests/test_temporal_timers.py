"""Phase 5: a scheduled event is a Temporal timer; it is raised when it runs out.

A ``runtime.scheduled_event`` row is inserted for a started case (what the ``schedule_event``
sender does), and the workflow, woken by the next look at the case, keeps a timer for it. A row
cancelled before its time (a hold, a cancel) must never be raised.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio

from app.temporal.client import wake_case
from app.temporal.worker import build_worker
from itests.test_temporal_gate1 import Rig, _review_is_open, rig, until  # noqa: F401

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"


async def _schedule(r: Rig, case: str, key: str, seconds: int) -> str:
    uid = await r.write(
        "INSERT INTO runtime.scheduled_event (created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, event_type, due_at, dedupe_key, data, source_kind) "
        f"SELECT '{SYSTEM}', '{SYSTEM}', tenant_uid, uid, 'workflow.timer.s02_reminder.due', "
        f"now() + interval '{seconds} seconds', '{key}', '{{}}'::jsonb, 'step_action' "
        f"FROM runtime.onboarding_case WHERE uid = '{case}' RETURNING uid"
    )
    return str(uid)


async def _status(r: Rig, uid: str) -> str:
    return str(await r.scalar(f"SELECT status FROM runtime.scheduled_event WHERE uid = '{uid}'"))


async def test_a_scheduled_event_is_raised_when_its_timer_runs_out(rig: Rig) -> None:
    case = await rig.start_case("timer-a")
    async with build_worker(rig.env.client, rig.settings, rig.activities().all()):
        await wake_case(rig.env.client, rig.settings, case)
        await until(lambda: _review_is_open(rig, case), "the first evaluation to settle")
        uid = await _schedule(rig, case, "timer-a-1", 3)
        await wake_case(rig.env.client, rig.settings, case)  # the next look finds the row

        async def delivered() -> bool:
            return await _status(rig, uid) == "delivered"

        await until(delivered, "the scheduled event to be delivered", seconds=40)
        landed = await rig.scalar(
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' AND dedupe_key = 'timer-a-1'"
        )
        assert landed == 1  # raised once, through the event door


async def test_a_scheduled_event_cancelled_before_its_time_is_never_raised(rig: Rig) -> None:
    case = await rig.start_case("timer-b")
    async with build_worker(rig.env.client, rig.settings, rig.activities().all()):
        await wake_case(rig.env.client, rig.settings, case)
        await until(lambda: _review_is_open(rig, case), "the first evaluation to settle")
        uid = await _schedule(rig, case, "timer-b-1", 4)
        await wake_case(rig.env.client, rig.settings, case)
        await asyncio.sleep(1)
        await rig.write(
            f"UPDATE runtime.scheduled_event SET status = 'cancelled' WHERE uid = '{uid}' "
            "RETURNING uid"
        )
        await wake_case(rig.env.client, rig.settings, case)  # the look that drops the timer
        await asyncio.sleep(7)  # well past the due time
        assert await _status(rig, uid) == "cancelled"
        landed = await rig.scalar(
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' AND dedupe_key = 'timer-b-1'"
        )
        assert landed == 0
