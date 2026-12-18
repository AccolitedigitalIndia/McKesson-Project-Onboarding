"""Per-task clocks on Temporal: a deadline on the Sales review task of Secure VOC.

The clock is put on the draft of the v2 workflow through the Configurator's own repository (what
``PUT /configurator/steps/{id}/task-clocks/{name}`` calls) before it is published, so the test
runs the workflow a configurator would produce, not a hand-made one.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app import task_clocks as tc
from app.repository.configurator import ConfiguratorRepository
from app.repository.writes import DecisionWriter
from app.temporal.client import wake_case
from app.temporal.worker import build_worker
from itests.test_temporal_gate1 import (  # noqa: F401
    SALES_REVIEW,
    Rig,
    _review_is_open,
    rig,
    running_rig,
    until,
)

SALES_REVIEW_POSITION = 30  # the create_task action of Step 1 (itests/db/v2/100_workflow_v2.sql)


def _adding(clock: tc.TaskClock) -> object:
    async def add(conn: AsyncConnection) -> None:
        session = AsyncSession(bind=conn)
        step = (
            await conn.exec_driver_sql(
                "SELECT s.uid FROM config.workflow_step s "
                "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
                "JOIN config.workflow w ON w.uid = v.workflow_uid "
                "WHERE w.workflow_key = 'onboarding_v2' AND s.code = 'S01' AND v.status = 'draft'"
            )
        ).scalar_one()
        repo = ConfiguratorRepository(session)
        assert await repo.task_clock_problems(step, clock) == []
        await repo.put_task_clock(step, "S01", "review", clock)
        assert "review" in await repo.task_clocks(step)  # and it reads back

    return add


async def _escalation_open(r: Rig, case: str) -> bool:
    return await r.open_task(case, tc.DEFAULT_TITLE[:30]) is not None


async def test_a_task_past_its_deadline_raises_a_team_lead_task_that_can_cancel_the_case(
    fresh_workflow_schema: str,
) -> None:
    clock = tc.TaskClock(task_position=SALES_REVIEW_POSITION, after="4 seconds")
    async with running_rig(fresh_workflow_schema, _adding(clock)) as r:  # type: ignore[arg-type]
        case = await r.start_case("clock-a")
        async with build_worker(r.env.client, r.settings, r.activities().all()):
            await wake_case(r.env.client, r.settings, case)
            await until(lambda: _review_is_open(r, case), "the Sales review task")
            due = await r.scalar(
                "SELECT due_at FROM runtime.task WHERE onboarding_case_uid = "
                f"'{case}' AND title LIKE '{SALES_REVIEW}%'"
            )
            assert due is not None, "the task shows its deadline"
            await until(lambda: _escalation_open(r, case), "the team lead's task", seconds=60)
            role = await r.scalar(
                "SELECT for_role FROM runtime.task WHERE onboarding_case_uid = "
                f"'{case}' AND title LIKE '{tc.DEFAULT_TITLE[:30]}%'"
            )
            assert role == "onboarding.team_lead"
            task = await r.open_task(case, tc.DEFAULT_TITLE[:30])
            response = await r.staff.post(
                f"/tasks/{task}/approve",
                json={"actor": "t.lead", "answer": "cancel", "note": "customer unreachable"},
            )
            assert response.status_code == 200, response.text
            await wake_case(r.env.client, r.settings, case)

            async def cancelled() -> bool:
                status = await r.scalar(
                    f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'"
                )
                return status == "cancelled"

            await until(cancelled, "the case to be cancelled by the team lead")


async def test_completing_the_task_in_time_stops_the_clock(fresh_workflow_schema: str) -> None:
    clock = tc.TaskClock(task_position=SALES_REVIEW_POSITION, after="8 seconds")
    async with running_rig(fresh_workflow_schema, _adding(clock)) as r:  # type: ignore[arg-type]
        case = await r.start_case("clock-b")
        async with build_worker(r.env.client, r.settings, r.activities().all()):
            await wake_case(r.env.client, r.settings, case)
            await until(lambda: _review_is_open(r, case), "the Sales review task")
            await r.release(case)  # in time
            await wake_case(r.env.client, r.settings, case)
            await asyncio.sleep(12)  # well past the deadline
            assert not await _escalation_open(r, case)
            kinds = await r.scalar(
                "SELECT string_agg(status, ',') FROM runtime.scheduled_event WHERE "
                f"onboarding_case_uid = '{case}' AND source_kind = 'task_clock'"
            )
            assert kinds == "cancelled"


async def test_a_hold_stops_the_clock_and_the_resume_gives_back_the_time_left(rig: Rig) -> None:
    case = await rig.start_case("clock-c")
    await rig.write(
        "INSERT INTO runtime.scheduled_event (created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, event_type, due_at, dedupe_key, data, source_kind, source_name) "
        "SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', "
        "tenant_uid, uid, 'workflow.timer.s01_review.task_due', now() + interval '100 seconds', "
        f"'clock-c-1', '{{}}'::jsonb, 'task_clock', 'review' FROM runtime.onboarding_case "
        f"WHERE uid = '{case}' RETURNING uid"
    )
    async with rig.sessions() as session:
        writer = DecisionWriter(session)
        await writer._pause_task_clocks(uuid.UUID(case))
        await session.commit()
    paused = await rig.scalar(
        "SELECT paused_remaining_seconds FROM runtime.scheduled_event "
        "WHERE dedupe_key = 'clock-c-1' AND status = 'paused'"
    )
    assert paused is not None and 90 < float(paused) <= 100
    async with rig.sessions() as session:
        await DecisionWriter(session)._resume_task_clocks(uuid.UUID(case))
        await session.commit()
    left = await rig.scalar(
        "SELECT extract(epoch FROM due_at - now()) FROM runtime.scheduled_event "
        "WHERE dedupe_key = 'clock-c-1' AND status = 'scheduled' "
        "AND paused_remaining_seconds IS NULL"
    )
    assert left is not None and 80 < float(left) <= 100
