"""Time as an event, end to end.

Nothing fires on a timer. A step (or an SLA clock) asks for an event to arrive later; the executor
saves it as a scheduled event; when it is due it is delivered through the event door; the controller
then responds to it like to any other event.

Two flows are tried:

* the invitation flow on S05: the invitation is sent, 48 hours later a reminder task is made, and
  that moment schedules an expiry task 72 hours on;
* the SLA clock: S01 done starts the onboarding clock, which schedules its warning and its breach.

Time is moved by pulling the saved due times back (a test cannot wait nine business days).
Everything runs in one transaction that is rolled back.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from app.runtime.actions import default_factory as event_actions
from app.runtime.scheduled import deliver_due
from app.testui.service import _scheduled
from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    begin,
    client,
    contact_start,
    db,
    evaluate,
    event,
    one,
    post,
    published,
    step_status,
)
from tests.integration.test_s01_chain import sessions, settle

REMINDER = "workflow.timer.s05_invitation.reminder_due"
EXPIRY = "workflow.timer.s05_invitation.expiry_due"


async def rows(conn: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in (await conn.exec_driver_sql(sql)).all()]


async def scheduled(conn: AsyncConnection, case: str) -> dict[str, str]:
    """The scheduled events of the onboarding: type -> status."""
    found = await rows(
        conn,
        "SELECT event_type, status FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}'",
    )
    return {str(t): str(s) for t, s in found}


async def task_titles(conn: AsyncConnection, case: str) -> list[str]:
    found = await rows(
        conn,
        "SELECT payload->>'title' FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND action_type = 'create_task' "
        "AND payload->>'queue' = 'onboarding_specialist' "
        "AND last_error IS DISTINCT FROM 'Not sent: it came due while the onboarding was on hold' "
        "AND (payload->>'title' LIKE 'Remind the customer%' "
        "OR payload->>'title' LIKE 'The invitation has expired%')",
    )
    return sorted(str(r[0]) for r in found)


async def move_time_forward(conn: AsyncConnection, case: str, days: int) -> None:
    """As if ``days`` days had passed: every event still to come is pulled closer."""
    await conn.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET due_at = due_at - interval '{days} days' "
        f"WHERE onboarding_case_uid = '{case}' AND status = 'scheduled'"
    )


async def deliver(conn: AsyncConnection, case: str) -> int:
    return await deliver_due(sessions(conn), event_actions(), case_uid=uuid.UUID(case))


async def at_s05(client: httpx.AsyncClient, conn: AsyncConnection, opportunity: str) -> str:  # noqa: F811
    """An onboarding whose contact is approved, launched and invited: S05 is open."""
    case = await begin(client, opportunity)
    await settle(conn, case)
    approved = event(
        "command_center.contact.decided", {"onboarding_id": case}, status="approved", actor="a.b"
    )
    assert (await post(client, approved)).status_code == 202
    launched = event("command_center.launch.confirmed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, launched)).status_code == 202
    await settle(conn, case)
    assert (await step_status(conn, case))["S05"] == "started"
    return case


async def test_the_invitation_flow_is_a_chain_of_events(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_s05(client, db, "006-timer-1")

    # the invitation was sent, so S05 asked for the reminder event, 48 hours on. No task yet.
    assert (await scheduled(db, case))[REMINDER] == "scheduled"
    async with sessions(db)() as session:
        shown = {e.event_type: e.scheduled_by for e in await _scheduled(session, uuid.UUID(case))}
    assert shown[REMINDER] == "S05 Customer access: SLA rule invitation"
    assert EXPIRY not in await scheduled(db, case)
    assert await one(
        db,
        "SELECT due_at > now() + interval '47 hours' AND due_at < now() + interval '49 hours' "
        f"FROM runtime.scheduled_event WHERE onboarding_case_uid = '{case}' "
        f"AND event_type = '{REMINDER}'",
    )
    assert await task_titles(db, case) == []
    assert await deliver(db, case) == 0, "nothing is due yet"

    # 48 hours pass: the reminder event arrives; the reminder task is made, and the expiry is
    # asked for, 72 hours on
    await move_time_forward(db, case, 3)
    assert await deliver(db, case) == 1
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}' "
            f"AND event_type = '{REMINDER}'",
        )
        == 1
    ), "it came in through the event door"
    await settle(db, case)
    assert await task_titles(db, case) == [
        "Remind the customer to sign in: the invitation was sent 48 hours ago"
    ]
    status = await scheduled(db, case)
    assert status[REMINDER] == "delivered" and status[EXPIRY] == "scheduled"
    assert await one(
        db,
        "SELECT due_at > now() + interval '71 hours' AND due_at < now() + interval '73 hours' "
        f"FROM runtime.scheduled_event WHERE onboarding_case_uid = '{case}' "
        f"AND event_type = '{EXPIRY}'",
    )

    # 72 hours later: the expiry event arrives and its task is made
    await move_time_forward(db, case, 4)
    assert await deliver(db, case) == 1
    await settle(db, case)
    assert await task_titles(db, case) == [
        "Remind the customer to sign in: the invitation was sent 48 hours ago",
        "The invitation has expired: decide what to do",
    ]
    assert await deliver(db, case) == 0, "an event is delivered once"
    await settle(db, case)
    assert len(await task_titles(db, case)) == 2, "and nothing is made twice"


async def test_an_event_that_arrives_after_the_customer_signed_in_does_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_s05(client, db, "006-timer-2")
    signed_in = event("portal.customer.signed_in", {"onboarding_id": case})
    assert (await post(client, signed_in)).status_code == 202
    await settle(db, case)
    assert (await step_status(db, case))["S05"] == "done"
    # the reminder is still scheduled, nobody cancelled it: it arrives and finds nothing to do
    await move_time_forward(db, case, 30)
    assert await deliver(db, case) >= 1
    await settle(db, case)
    assert await task_titles(db, case) == []
    assert EXPIRY not in await scheduled(db, case)


async def test_the_onboarding_clock_schedules_its_warning_and_its_breach(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = str((await post(client, contact_start("006-timer-3"))).json()["onboarding_case_uid"])
    await settle(db, case)  # S01 is done: the onboarding clock has started
    assert await scheduled(db, case) == {
        "workflow.sla.onboarding_time.warning": "scheduled",
        "workflow.sla.onboarding_time.breach": "scheduled",
    }
    assert await one(
        db,
        "SELECT w.due_at > now() + interval '8 days' AND w.due_at < b.due_at "
        "FROM runtime.scheduled_event w, runtime.scheduled_event b "
        f"WHERE w.onboarding_case_uid = '{case}' AND b.onboarding_case_uid = '{case}' "
        "AND w.event_type LIKE '%.warning' AND b.event_type LIKE '%.breach'",
    )  # 8 business days on the McKesson calendar are at least 8 days away
    async with sessions(db)() as session:
        shown = await _scheduled(session, uuid.UUID(case))
    assert {e.scheduled_by for e in shown} == {
        "S01 Onboarding started: started the SLA clock onboarding_time"
    }
    stamped = await rows(
        db,
        "SELECT e.source_kind, e.source_name, st.code FROM runtime.scheduled_event e "
        "JOIN runtime.workflow_step_instance i ON i.uid = e.workflow_step_instance_uid "
        "JOIN config.workflow_step st ON st.uid = i.workflow_step_uid "
        f"WHERE e.onboarding_case_uid = '{case}'",
    )
    assert stamped == [("sla_clock", "onboarding_time", "S01")] * 2, "stamped on the row itself"
    count = len(await scheduled(db, case))
    await evaluate(db, case)
    await settle(db, case)
    assert len(await scheduled(db, case)) == count, "a later evaluation schedules nothing again"

    # the warning and the target pass: both arrive as events
    await move_time_forward(db, case, 30)
    assert await deliver(db, case) == 2
    arrived = await rows(
        db,
        "SELECT event_type FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND event_type LIKE 'workflow.sla.%' "
        "ORDER BY event_type",
    )
    assert arrived == [
        ("workflow.sla.onboarding_time.breach",),
        ("workflow.sla.onboarding_time.warning",),
    ]
    await settle(db, case)  # no step responds to them yet: the controller reads and moves on


async def hold(client: httpx.AsyncClient, conn: AsyncConnection, case: str) -> None:  # noqa: F811
    held = event(
        "command_center.onboarding.held",
        {"onboarding_id": case},
        actor="a.b",
        reason="awaiting_customer",
    )
    assert (await post(client, held)).status_code == 202
    await settle(conn, case)
    assert await one(conn, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'") == (
        "on_hold"
    )


async def test_a_reminder_that_comes_due_during_a_hold_is_dropped_not_sent_after_the_resume(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_s05(client, db, "006-timer-hold-1")
    await hold(client, db, case)
    await move_time_forward(db, case, 3)
    assert await deliver(db, case) == 1
    await settle(db, case)
    assert await task_titles(db, case) == [], "nothing is sent while the onboarding is on hold"

    resumed = event("command_center.onboarding.resumed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, resumed)).status_code == 202
    await settle(db, case)
    assert await one(db, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'") == (
        "active"
    )
    assert await task_titles(db, case) == [], "the late reminder is not sent after the resume"
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND status = 'done' AND sent_at IS NULL "
            "AND last_error LIKE 'Not sent%'",
        )
        == 1
    ), "it is recorded as dropped"


async def test_an_expiry_that_comes_due_during_a_hold_is_still_answered(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_s05(client, db, "006-timer-hold-2")
    await move_time_forward(db, case, 3)
    assert await deliver(db, case) == 1
    await settle(db, case)  # the reminder task is made and the expiry is scheduled
    assert EXPIRY in await scheduled(db, case)

    await hold(client, db, case)
    await move_time_forward(db, case, 4)
    assert await deliver(db, case) == 1
    await settle(db, case)
    assert "The invitation has expired: decide what to do" in await task_titles(db, case)
