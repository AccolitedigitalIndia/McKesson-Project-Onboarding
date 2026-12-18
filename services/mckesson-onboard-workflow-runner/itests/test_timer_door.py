"""POST /timer-events: the timer-listener's door. It delivers a timer the runner recorded, and
nothing else (review of PR 83, items 1 and 3).

Runs on the V2 workflow like ``test_workflow_v2.py`` and uses its helpers.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import EVENT_SOURCE, TIMER_LISTENER
from app.carriers.fake import RecordingCarrier
from app.runtime.scheduled import republish_scheduled
from itests.helpers import (  # noqa: F401  (fixtures)
    build_client,
    client,
    db,
    event,
    post,
    sessions,
    settle,
)
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures and helpers)
    hibcc_has_a_hin,
    open_tasks,
    released,
    reminder_row,
    rows,
    titled,
)

REMINDER = "workflow.timer.s02_reminder.due"


def timer_body(case: str, key: str, event_type: str = REMINDER) -> dict[str, Any]:
    return {"event_type": event_type, "onboarding_id": case, "dedupe_key": key}


async def timer_post(
    db: AsyncConnection,  # noqa: F811
    body: dict[str, Any],
    caller: str = TIMER_LISTENER,
) -> httpx.Response:
    async with build_client(db, caller=caller) as listener:
        return await listener.post("/timer-events", json=body)


async def test_a_recorded_timer_is_delivered_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "td-1")
    key, status = await reminder_row(db, case)
    assert status == "scheduled"
    first = await timer_post(db, timer_body(case, key))
    assert first.status_code == 202, first.text
    assert await reminder_row(db, case) == (key, "delivered")
    again = await timer_post(db, timer_body(case, key))
    assert again.status_code == 200
    assert await rows(
        db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{key}'"
    ) == [(1,)]
    await settle(db, case)
    assert titled(await open_tasks(db, case), "48 hours")


async def test_a_timer_nobody_scheduled_is_not_accepted_and_nothing_is_stored(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """A message for a schedule the database never recorded (or has not committed yet): 409, so the
    listener tries again later; it never becomes an event."""
    case = await released(client, db, "td-2")
    response = await timer_post(db, timer_body(case, "no-such-timer-key"))
    assert response.status_code == 409
    assert await rows(
        db, "SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = 'no-such-timer-key'"
    ) == [(0,)]


async def test_another_cases_timer_key_is_not_accepted(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case_a = await released(client, db, "td-3a")
    case_b = await released(client, db, "td-3b")
    key_b, _ = await reminder_row(db, case_b)
    assert (await timer_post(db, timer_body(case_a, key_b))).status_code == 409
    assert await reminder_row(db, case_b) == (key_b, "scheduled")


async def test_the_event_type_must_be_the_one_that_was_scheduled(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The key of a reminder cannot raise any other event."""
    case = await released(client, db, "td-4")
    key, _ = await reminder_row(db, case)
    other = timer_body(case, key, event_type="command_center.onboarding.cancelled")
    assert (await timer_post(db, other)).status_code == 409
    assert await reminder_row(db, case) == (key, "scheduled")


async def test_a_cancelled_timer_is_answered_and_not_stored(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "td-5")
    key, _ = await reminder_row(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET status = 'cancelled' WHERE dedupe_key = '{key}'"
    )
    response = await timer_post(db, timer_body(case, key))
    assert response.status_code == 200
    assert response.json()["status"] == "ignored"
    assert await rows(
        db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{key}'"
    ) == [(0,)]


async def test_an_outside_event_that_reuses_a_cancelled_timers_key_is_not_ignored(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Only a timer of the same onboarding counts as a cancelled timer: an event of another case, or
    one that names no onboarding, with the same key and type is an event like any other."""
    case = await released(client, db, "td-5b")
    other = await released(client, db, "td-5c")
    key, _ = await reminder_row(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET status = 'cancelled' WHERE dedupe_key = '{key}'"
    )

    # the same key and type, for another onboarding: stored, not ignored
    elsewhere = await post(client, event(REMINDER, {"onboarding_id": other}, dedupe_key=key))
    assert elsewhere.status_code == 202 and elsewhere.json()["status"] == "accepted"
    # and the cancelled timer's own onboarding still ignores it
    own = await timer_post(db, timer_body(case, key))
    assert own.status_code == 200 and own.json()["status"] == "ignored"


async def test_the_event_source_key_is_refused_here(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "td-6")
    key, _ = await reminder_row(db, case)
    response = await timer_post(db, timer_body(case, key), caller=EVENT_SOURCE)
    assert response.status_code == 403


async def test_the_timer_listener_key_does_not_open_the_event_door(
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """A stolen listener key can deliver recorded timers only, never raise an event."""
    async with build_client(db, caller=TIMER_LISTENER) as listener:
        response = await listener.post(
            "/events", json=event("portal.customer.signed_in", {"onboarding_id": str(uuid.uuid4())})
        )
    assert response.status_code == 403


# ---------------------------------------------------------------- the cut-over (item 2)
async def test_republishing_sends_every_scheduled_row_once_and_nothing_else(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Rows saved while no carrier was set were never published. At the cut-over to Service Bus
    they are sent once; a delivered or cancelled row is not."""
    case = await released(client, db, "td-7")
    key, _ = await reminder_row(db, case)
    lockout = await rows(
        db,
        "SELECT dedupe_key FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'workflow.timer.s02_lockout.due'",
    )
    lock_key = str(lockout[0][0])
    await db.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET status = 'cancelled' WHERE dedupe_key = '{lock_key}'"
    )
    carrier = RecordingCarrier()
    sent = await republish_scheduled(sessions(db), carrier, case_uid=uuid.UUID(case))
    assert sent == 1
    assert [(t.dedupe_key, t.event_type) for t in carrier.scheduled] == [(key, REMINDER)]
    assert all(t.due_at.tzinfo is not None for t in carrier.scheduled)


async def test_republishing_goes_on_after_one_timer_cannot_be_sent(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await released(client, db, "td-8")
    carrier = RecordingCarrier()
    carrier.fail_next = RuntimeError("service bus down")
    sent = await republish_scheduled(sessions(db), carrier, case_uid=uuid.UUID(case))
    assert sent == 1  # the first failed, the second was sent
    assert len(carrier.scheduled) == 1


class _DownCarrier:
    """Service Bus is unreachable: every call fails."""

    def __init__(self) -> None:
        self.calls = 0

    async def schedule(self, timer: object) -> None:
        self.calls += 1
        raise ConnectionError("service bus unreachable")


class _SlowCarrier:
    """Every call takes longer than the time allowed for one."""

    def __init__(self) -> None:
        self.calls = 0

    async def schedule(self, timer: object) -> None:
        self.calls += 1
        await asyncio.sleep(5)


async def test_republishing_stops_after_a_run_of_failures_and_logs_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Service Bus down at the cut-over: the pass gives up after a few failures in a row instead of
    trying every row, and says so once (not one traceback per row)."""
    for n in range(3):
        await released(client, db, f"td-9{n}")
    carrier = _DownCarrier()
    sent = await republish_scheduled(sessions(db), carrier, max_consecutive_failures=2)  # type: ignore[arg-type]
    assert sent == 0
    assert carrier.calls == 2  # 6 rows are waiting; it stopped after two failures in a row
    stopped = [r for r in caplog.records if "timer_republish_stopped" in r.getMessage()]
    assert len(stopped) == 1
    assert not [r for r in caplog.records if r.exc_info and "timer_republish" in r.getMessage()]


async def test_republishing_gives_up_on_a_call_that_takes_too_long(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    await released(client, db, "td-10")
    carrier = _SlowCarrier()
    began = time.monotonic()
    sent = await republish_scheduled(
        sessions(db),  # noqa: F811
        carrier,  # type: ignore[arg-type]
        per_call_seconds=0.2,
        max_consecutive_failures=1,
    )
    assert sent == 0
    assert carrier.calls == 1
    assert time.monotonic() - began < 2


async def test_republishing_stops_at_its_deadline(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    await released(client, db, "td-11")
    carrier = RecordingCarrier()
    sent = await republish_scheduled(sessions(db), carrier, deadline_seconds=0)
    assert sent == 0 and carrier.scheduled == []
