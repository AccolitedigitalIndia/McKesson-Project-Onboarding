"""Timers and SLA clocks, end to end: S01 done starts the clock; its timers are saved and the
onboarding gets a wake-up; when a timer is due the evaluation fires it once; an onboarding that is
not active is not woken again and again. (A step that finishes cancels its timers: tested in the
engine, tests/timers.)

Time is moved by pulling the saved due times back (a test cannot wait nine business days).
Everything runs in one transaction that is rolled back.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.runtime.claim import PendingEvent
from app.runtime.evaluation import evaluate_onboarding
from app.runtime.inbox import scan_inbox
from app.runtime.timers import wake_onboarding
from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    client,
    contact_start,
    db,
    evaluate,
    one,
    post,
    published,
)
from tests.integration.test_s01_chain import sessions, settle


async def rows(conn: AsyncConnection, sql: str) -> list[tuple[object, ...]]:
    return [tuple(r) for r in (await conn.exec_driver_sql(sql)).all()]


async def timers(conn: AsyncConnection, case: str) -> dict[tuple[str, str], tuple[str, int]]:
    found = await rows(
        conn,
        "SELECT source, kind, status, fire_count FROM runtime.action_timer "
        f"WHERE onboarding_case_uid = '{case}'",
    )
    return {(str(s), str(k)): (str(st), int(n)) for s, k, st, n in found}  # type: ignore[call-overload]


async def timer_actions(conn: AsyncConnection, case: str) -> list[tuple[object, ...]]:
    return await rows(
        conn,
        "SELECT action_type, payload->>'event', payload->>'source', idempotency_key "
        "FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND idempotency_key LIKE '%:timer:%' "
        "ORDER BY idempotency_key",
    )


async def move_time_forward(conn: AsyncConnection, case: str, days: int) -> None:
    """As if ``days`` days had passed: every saved due time is pulled back."""
    await conn.exec_driver_sql(
        f"UPDATE runtime.action_timer SET due_at = due_at - interval '{days} days' "
        f"WHERE onboarding_case_uid = '{case}' AND status = 'pending'"
    )
    await conn.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET next_wake_up = next_wake_up - interval '{days} days' "
        f"WHERE uid = '{case}' AND next_wake_up IS NOT NULL"
    )


async def started_case(client: httpx.AsyncClient, conn: AsyncConnection, opportunity: str) -> str:  # noqa: F811
    case = str((await post(client, contact_start(opportunity))).json()["onboarding_case_uid"])
    await settle(conn, case)  # S01 is done: the onboarding clock has started
    return case


CLOCK = "clock:onboarding_time"


async def test_s01_done_starts_the_onboarding_clock_and_sets_its_timers_and_the_wake_up(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-1")
    events = await rows(
        db,
        "SELECT m.milestone_key, e.effect FROM runtime.sla_clock_event e "
        "JOIN config.sla_milestone m ON m.uid = e.sla_milestone_uid "
        f"WHERE e.onboarding_case_uid = '{case}'",
    )
    assert events == [("onboarding_started", "start")]
    assert await timers(db, case) == {
        (CLOCK, "reminder"): ("pending", 0),
        (CLOCK, "expiry"): ("pending", 0),
    }
    wake, warn = (
        await rows(
            db,
            "SELECT c.next_wake_up, (SELECT due_at FROM runtime.action_timer t "
            "WHERE t.onboarding_case_uid = c.uid AND t.kind = 'reminder') "
            f"FROM runtime.onboarding_case c WHERE c.uid = '{case}'",
        )
    )[0]
    assert wake is not None and wake == warn, "the wake-up is the earliest pending timer"
    # 8 business days on the McKesson calendar are at least 8 days away
    assert await one(
        db,
        "SELECT next_wake_up > now() + interval '8 days' "
        f"FROM runtime.onboarding_case WHERE uid = '{case}'",
    )


async def test_a_second_evaluation_sets_no_timer_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-2")
    before = await timers(db, case)
    await evaluate(db, case)
    assert await timers(db, case) == before
    assert await timer_actions(db, case) == []


async def test_the_warning_fires_once_when_it_is_due(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-3")
    await move_time_forward(db, case, 30)  # past the warning and past the target
    await evaluate(db, case)
    assert await timers(db, case) == {
        (CLOCK, "reminder"): ("done", 1),
        (CLOCK, "expiry"): ("done", 1),
    }
    fired = await timer_actions(db, case)
    assert [(a, e, s) for a, e, s, _ in fired] == [
        ("raise_event", "sla_breach", CLOCK),
        ("raise_event", "sla_warning", CLOCK),
    ]
    await evaluate(db, case)  # a second wake-up changes nothing
    assert await timer_actions(db, case) == fired
    assert await one(
        db, f"SELECT next_wake_up IS NULL FROM runtime.onboarding_case WHERE uid = '{case}'"
    )


async def test_nothing_fires_while_the_onboarding_is_on_hold(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-4")
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET status = 'on_hold' WHERE uid = '{case}'"
    )
    await move_time_forward(db, case, 30)
    await evaluate(db, case)
    assert await timer_actions(db, case) == [], "nothing fires while it is on hold"


async def test_waking_the_onboarding_fires_what_is_due_and_nothing_polls_for_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-5")
    await move_time_forward(db, case, 30)
    # a scan finds nothing: a due wake-up alone does not make an onboarding due
    seen = Recorder()
    assert (await scan_inbox(sessions(db), seen)).cases == 0 and seen.cases == []
    assert await timer_actions(db, case) == []
    # a caller that names the onboarding wakes it
    assert await wake_onboarding(sessions(db), evaluate_onboarding, uuid.UUID(case)) is True
    assert len(await timer_actions(db, case)) == 2
    # and a second call changes nothing
    assert await wake_onboarding(sessions(db), evaluate_onboarding, uuid.UUID(case)) is True
    assert len(await timer_actions(db, case)) == 2


class Recorder:
    def __init__(self) -> None:
        self.cases: list[uuid.UUID] = []

    async def __call__(
        self, session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]
    ) -> None:
        self.cases.append(case)


async def test_the_wake_route_evaluates_the_onboarding_and_refuses_an_unknown_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "006-timer-6")
    await move_time_forward(db, case, 30)
    # the test app has no lifespan: give it the session factory the worker would have made
    client._transport.app.state.session_factory = sessions(db)  # type: ignore[attr-defined]
    response = await client.post(f"/onboardings/{case}/wake")
    assert response.status_code == 200 and response.json()["evaluated"] is True
    assert len(await timer_actions(db, case)) == 2
    missing = await client.post(f"/onboardings/{uuid.uuid4()}/wake")
    assert missing.status_code == 404
