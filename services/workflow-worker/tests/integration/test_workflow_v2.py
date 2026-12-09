"""Workflow v2, step 1 (ON SVOC): the entities, the four lookups, the HIN, the score, Step 2.

Seeds from ``int-test/db/v2``, published next to the 21-step workflow (which it must not change).
Everything runs in one rolled-back transaction, with the controller, the executor and the
simulated adapters, as ``test_s01_chain`` does. Time is moved by pulling the saved due times back.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.runtime.actions import default_factory as event_actions
from app.runtime.scheduled import deliver_due
from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    client,
    contact_start,
    db,
    evaluate,
    event,
    post,
    step_status,
)
from tests.integration.test_s01_chain import sessions, settle
from tests.integration.test_tasks import approve_body
from tests.sql_files import SCRIPTS_DIR, scripts, statements

V2 = SCRIPTS_DIR / "v2"


@pytest_asyncio.fixture(scope="module")
async def published(database_url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(normalize_url(database_url))
    async with engine.connect() as conn:
        outer = await conn.begin()
        for path in [
            *scripts(),
            SCRIPTS_DIR / "publish" / "090_publish.sql",
            *sorted(V2.glob("*.sql")),
        ]:
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
        yield conn
        await outer.rollback()
    await engine.dispose()


def v2_start(opportunity: str) -> dict[str, object]:
    return {**contact_start(opportunity), "customer_type": "wf_v2"}


async def begin_v2(client: httpx.AsyncClient, opportunity: str) -> str:  # noqa: F811
    response = await post(client, v2_start(opportunity))
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def rows(db: AsyncConnection, sql: str) -> list[tuple[object, ...]]:  # noqa: F811
    return [tuple(r) for r in (await db.exec_driver_sql(sql)).all()]


async def open_tasks(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    """Title -> queue of the tasks still open."""
    found = await rows(
        db,
        "SELECT t.title, q.queue_key FROM runtime.task t "
        "JOIN config.queue q ON q.uid = t.queue_uid "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.status IN ('open', 'in_progress')",
    )
    return {str(t): str(q) for t, q in found}


async def task_id(db: AsyncConnection, case: str, title_start: str) -> str:  # noqa: F811
    found = await rows(
        db,
        f"SELECT uid FROM runtime.task WHERE onboarding_case_uid = '{case}' "
        f"AND title LIKE '{title_start}%'",
    )
    assert len(found) == 1, found
    return str(found[0][0])


async def scheduled(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT event_type, status FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}'",
    )
    return {str(t): str(s) for t, s in found}


async def decisions(db: AsyncConnection, case: str) -> list[str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT kind || ':' || outcome FROM runtime.onboarding_case_decision "
        f"WHERE onboarding_case_uid = '{case}' ORDER BY decided_at",
    )
    return [str(r[0]) for r in found]


async def move_time(db: AsyncConnection, case: str, days: int) -> None:  # noqa: F811
    """As if ``days`` days had passed: every event still to come is pulled closer."""
    await db.exec_driver_sql(
        "UPDATE runtime.scheduled_event SET due_at = due_at - make_interval(days => "
        f"{days}) WHERE onboarding_case_uid = '{case}' AND status = 'scheduled'"
    )


@pytest.fixture
def hibcc_has_a_hin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.simulated.has_a_hin", lambda tenant_code: True)


@pytest.fixture
def hibcc_has_no_hin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.simulated.has_a_hin", lambda tenant_code: False)


async def test_a_wf_v2_start_runs_on_the_new_workflow_and_the_old_one_is_unchanged(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin_v2(client, "v2-start-1")
    await evaluate(db, case)
    assert await step_status(db, case) == {"S01": "started"}
    workflow = await rows(
        db,
        "SELECT w.workflow_key FROM runtime.onboarding_case c "
        "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
        f"JOIN config.workflow w ON w.uid = v.workflow_uid WHERE c.uid = '{case}'",
    )
    assert workflow == [("onboarding_v2",)]
    old = await post(
        client, {**contact_start("v2-start-2"), "customer_type": "independent_pharmacy"}
    )
    other = str(old.json()["onboarding_case_uid"])
    await evaluate(db, other)
    assert "S21" in await step_status(db, other)  # the 21-step workflow, as before


async def test_a_hin_from_hibcc_and_a_satisfied_score_start_step_2_at_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await begin_v2(client, "v2-happy-1")
    await settle(db, case)
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}
    assert await decisions(db, case) == ["augmentation:satisfied"]
    assert await open_tasks(db, case) == {}
    assert await scheduled(db, case) == {}  # no HIN to wait for: no timers
    results = await rows(
        db,
        "SELECT f.field_key FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key LIKE '%\\_result'",
    )
    assert {r[0] for r in results} == {
        "lexisnexis_result",
        "hibcc_result",
        "npi_result",
        "dnb_result",
    }


async def test_without_a_hin_a_task_asks_for_one_and_the_score_waits_for_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,
) -> None:
    case = await begin_v2(client, "v2-hin-1")
    await settle(db, case)
    assert await step_status(db, case) == {"S01": "started"}
    assert await decisions(db, case) == []  # the score has not run
    assert await open_tasks(db, case) == {
        "Request a HIN from HIBCC and record it": "onboarding_specialist"
    }
    assert set(await scheduled(db, case)) == {
        "workflow.timer.s01_hin.reminder_due",
        "workflow.timer.s01_hin.expiry_due",
    }
    # the person records the HIN HIBCC issued: the score runs, and Step 2 starts
    task = await task_id(db, case, "Request a HIN")
    done = await client.post(
        f"/tasks/{task}/approve", json=approve_body(identifiers={"hin": "HIN-0001"})
    )
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}
    assert await decisions(db, case) == ["augmentation:satisfied"]


async def test_the_hin_reminder_after_10_days_and_the_expiry_after_20(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,
) -> None:
    case = await begin_v2(client, "v2-hin-2")
    await settle(db, case)
    due = await rows(
        db,
        "SELECT event_type, round(extract(epoch FROM due_at - created_at) / 86400) "
        f"FROM runtime.scheduled_event WHERE onboarding_case_uid = '{case}' ORDER BY 2",
    )
    assert [(t, int(d)) for t, d in due] == [
        ("workflow.timer.s01_hin.reminder_due", 10),
        ("workflow.timer.s01_hin.expiry_due", 20),
    ]
    await move_time(db, case, 11)  # a day over, so it is due
    assert await deliver_due(sessions(db), event_actions(), case_uid=uuid.UUID(case)) == 1
    await settle(db, case)
    titles = await open_tasks(db, case)
    assert "Reminder: the HIN has not been issued (requested 10 days ago)" in titles
    assert not any(t.startswith("The HIN request has expired") for t in titles)
    await move_time(db, case, 10)
    await deliver_due(sessions(db), event_actions(), case_uid=uuid.UUID(case))
    await settle(db, case)
    assert any(t.startswith("The HIN request has expired") for t in await open_tasks(db, case))
    assert await step_status(db, case) == {"S01": "started"}  # still waiting for the HIN


async def test_a_reminder_that_comes_after_the_hin_was_recorded_makes_no_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,
) -> None:
    case = await begin_v2(client, "v2-hin-3")
    await settle(db, case)
    task = await task_id(db, case, "Request a HIN")
    await client.post(f"/tasks/{task}/approve", json=approve_body(identifiers={"hin": "HIN-0002"}))
    await settle(db, case)
    await move_time(db, case, 30)
    await deliver_due(sessions(db), event_actions(), case_uid=uuid.UUID(case))
    await settle(db, case)
    assert not any("HIN" in t for t in await open_tasks(db, case))


async def test_a_score_that_is_not_satisfied_gives_staff_a_review_and_the_customer_a_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def not_satisfied(self: object, *, tenant_code: str) -> bool:
        return False

    monkeypatch.setattr("app.adapters.simulated.SimulatedScoreClient.satisfied", not_satisfied)
    case = await begin_v2(client, "v2-score-1")
    await settle(db, case)
    assert await decisions(db, case) == ["augmentation:not_satisfied"]
    assert await open_tasks(db, case) == {
        "Review the augmentation: the score is not satisfied": "onboarding_specialist",
        "Give us additional details about your organization": "customer_tasks",
    }
    assert await step_status(db, case) == {"S01": "started"}  # Step 2 waits for the review
    # every task says who it is for: staff tasks an internal role, the customer's an external one
    assert await rows(
        db,
        "SELECT title, for_role, for_user_type FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' ORDER BY title",
    ) == [
        ("Give us additional details about your organization", "primary", "external"),
        (
            "Review the augmentation: the score is not satisfied",
            "onboarding_specialist",
            "internal",
        ),
    ]
    listed = (await client.get("/tasks", params={"onboarding_id": case})).json()
    assert {(t["role"], t["user_type"]) for t in listed} == {
        ("primary", "external"),
        ("onboarding_specialist", "internal"),
    }
    review = await task_id(db, case, "Review the augmentation")
    assert (await client.post(f"/tasks/{review}/approve", json=approve_body())).status_code == 200
    await settle(db, case)
    # Step 2 starts when the review is done; it does not wait for the customer
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}
    assert list(await open_tasks(db, case)) == [
        "Give us additional details about your organization"
    ]
