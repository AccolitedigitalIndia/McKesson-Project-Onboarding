"""S01 end to end: its actions create the records in order, the last one checks them, and a failed
check gives staff a task whose completion restarts S01.

Everything runs for real (the controller, the executor with the simulated adapters, the event
door) in one transaction that is rolled back, so the events of one test all carry the same
``received_at``. Production events arrive in separate transactions: a test that restarts S01
ages the earlier events first.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from app.adapters.factory import default_adapters
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    client,
    contact_start,
    db,
    evaluate,
    one,
    post,
    published,
    started,
)


def sessions(conn: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


async def settle(conn: AsyncConnection, case: str, rounds: int = 12) -> None:
    """Evaluate and send, over and over, until nothing is left to do."""
    services = ExecutorServices(adapters=default_adapters("simulated"))
    for _ in range(rounds):
        processed = await evaluate(conn, case)
        sent = (await scan_outbox(sessions(conn), default_factory(), services)).sent
        if processed == 0 and sent == 0:
            return
    raise AssertionError("the onboarding never settled")


async def s01(conn: AsyncConnection, case: str) -> tuple[str, int]:
    row = (
        await conn.exec_driver_sql(
            "SELECT i.status, i.run_no FROM runtime.workflow_step_instance i "
            "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
            f"WHERE i.onboarding_case_uid = '{case}' AND s.code = 'S01' "
            "ORDER BY i.run_no DESC LIMIT 1"
        )
    ).one()
    return str(row[0]), int(row[1])


async def has_step(conn: AsyncConnection, case: str, code: str) -> bool:
    return bool(
        await one(
            conn,
            "SELECT count(*) FROM runtime.workflow_step_instance i "
            "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
            f"WHERE i.onboarding_case_uid = '{case}' AND s.code = '{code}'",
        )
    )


async def onboard_events(conn: AsyncConnection, case: str) -> set[str]:
    found = await conn.exec_driver_sql(
        "SELECT event_type FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND event_type LIKE 'onboard.%'"
    )
    return {r[0] for r in found}


ALL_EVENTS = {
    "onboard.user.created",
    "onboard.account.created",
    "onboard.values.recorded",
    "onboard.identifiers.recorded",
    "onboard.external_ref.added",
    "onboard.workflow.initialised",
    "onboard.workflow.started",
    "onboard.records.validated",
}


async def test_s01_makes_the_records_checks_them_and_only_then_lets_s02_start(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = str((await post(client, contact_start("006-s01-1"))).json()["onboarding_case_uid"])
    await evaluate(db, case)
    assert not await has_step(db, case, "S02"), "S02 waits for S01's records to be valid"
    await settle(db, case)
    assert await s01(db, case) == ("done", 1)
    assert await onboard_events(db, case) == ALL_EVENTS
    assert await has_step(db, case, "S02"), "S02 starts once S01 is done"
    dead = await one(
        db,
        "SELECT count(*) FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND status = 'dead_letter'",
    )
    assert dead == 0


async def test_records_that_fail_the_check_stop_s01_and_make_a_task_for_staff(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-s01-2")  # no legal name, address, email value or NPI
    await settle(db, case)
    assert await s01(db, case) == ("started", 1)
    assert not await has_step(db, case, "S02"), "nothing after S01 starts"
    failed = (
        await db.exec_driver_sql(
            "SELECT status, last_error FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND status = 'dead_letter'"
        )
    ).all()
    assert len(failed) == 1 and failed[0][0] == "dead_letter"
    error = str(failed[0][1])
    assert error.startswith("ValidationFailed: ")
    for problem in ("legal_name_missing", "address_missing", "npi_missing"):
        assert problem in error
    task = (
        await db.exec_driver_sql(
            "SELECT q.queue_key, t.title, t.status, t.completion_event_type "
            "FROM runtime.task t JOIN config.queue q ON q.uid = t.queue_uid "
            f"WHERE t.onboarding_case_uid = '{case}' AND t.title LIKE 'The onboarding details%'"
        )
    ).all()
    assert [tuple(r) for r in task] == [
        (
            "onboarding_specialist",
            "The onboarding details need correcting",
            "open",
            "onboard.setup.restarted",
        )
    ]
    assert "onboard.records.validated" not in await onboard_events(db, case)


async def test_correcting_the_details_and_completing_the_task_restarts_s01(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-s01-3")
    await settle(db, case)
    assert await s01(db, case) == ("started", 1)
    task_uid = await one(
        db,
        f"SELECT uid FROM runtime.task WHERE onboarding_case_uid = '{case}' "
        "AND title = 'The onboarding details need correcting'",
    )
    # production events arrive in separate transactions; here they all share one, so age the
    # earlier ones: the restart counts only the events that come after it
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET received_at = received_at - interval '1 minute' "
        f"WHERE onboarding_case_uid = '{case}'"
    )
    corrected = await post(client, contact_start("006-s01-3"))
    assert corrected.status_code == 202, corrected.text
    assert corrected.json()["onboarding_case_uid"] == case, "the same onboarding"
    approved = await client.post(f"/tasks/{task_uid}/approve", json={"actor": "agent.one"})
    assert approved.status_code == 200, approved.text
    await settle(db, case)
    assert await s01(db, case) == ("done", 2), "a second run of S01, and it passed"
    assert await has_step(db, case, "S02")
    closed = await one(db, f"SELECT status FROM runtime.task WHERE uid = '{task_uid}'")
    assert closed == "done"
