"""Task types: found when a task is created, the lead alerted when it waits unassigned, the task put
back in the lead's queue when its assignee goes (``app.task_types``)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.tasks import TaskRepository
from app.task_types import AssignmentAlerts, TaskTypeRepository
from itests.helpers import (  # noqa: F401  (fixtures)
    ALL_PERMISSIONS,
    build_client,
    client,
    db,
    one,
    rows,
)
from itests.test_evaluation import begin
from itests.test_task_visibility import (
    CREDIT_LEAD,
    CREDIT_SPECIALIST,
    PEOPLE,
    PORTAL_ADMIN,
    owning_tenant,
)
from testing.seed_defaults import seed_defaults


async def seeded(db: AsyncConnection) -> None:  # noqa: F811
    """The default task types, as TASK_0004 seeds them where the workflow releases are applied."""
    await seed_defaults(db)


async def credit_task(db: AsyncConnection, case: str, title: str = "Credit review") -> str:  # noqa: F811
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        kind = await TaskTypeRepository(session).resolve("credit.specialist", title)
        uid = await TaskRepository(session).create(
            uuid.UUID(case),
            title,
            role="credit.specialist",
            user_type="internal",
            task_type=kind,
        )
        await session.commit()
    return str(uid)


async def age(db: AsyncConnection, task: str, hours: int) -> None:  # noqa: F811
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET created_at = now() - interval '{hours} hours' "
        f"WHERE uid = '{task}'"
    )


async def sweep(db: AsyncConnection) -> tuple[int, int]:  # noqa: F811
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        alerts = AssignmentAlerts(session)
        released = await alerts.release_orphans()
        raised = await alerts.raise_due(datetime.now(UTC))
        await session.commit()
    return raised, released


async def test_a_new_task_gets_the_longest_matching_type_of_its_department(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-1")
    await seeded(db)
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = TaskTypeRepository(session)
        assert await repo.resolve("credit.specialist", "Credit review") == "credit_review"
        assert await repo.resolve("credit.specialist", "Review the W-9") == "credit_document_review"
        assert await repo.resolve("mdm.specialist", "Review and create the SAP account") == (
            "mdm_account_review"
        )
        assert await repo.resolve("mdm.specialist", "Lift refused: the HIN is missing") == (
            "mdm_lift_refused"
        )
        assert await repo.resolve("onboarding.specialist", "Credit review") is None
        assert await repo.resolve("bd.sales_ae", "Credit review") is None
        assert await repo.resolve("credit.specialist", "Something else") is None
    task = await credit_task(db, case)
    assert await one(db, f"SELECT task_type FROM runtime.task WHERE uid = '{task}'") == (
        "credit_review"
    )


async def test_the_lead_is_alerted_once_the_wait_is_over_and_again_after_the_repeat(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-2")
    await seeded(db)
    # wall time, so the test does not depend on the day it runs
    await db.exec_driver_sql("UPDATE config.task_type SET business_hours_only = false")
    task = await credit_task(db, case)
    assert await sweep(db) == (0, 0), "a new task is not late"
    await age(db, task, 5)  # credit_review: 4 hours
    assert (await sweep(db))[0] == 1
    assert await sweep(db) == (0, 0), "not again before the repeat"
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET unassigned_alert_at = now() - interval '9 hours' "
        f"WHERE uid = '{task}'"
    )
    assert (await sweep(db))[0] == 1
    assert await rows(
        db, f"SELECT unassigned_alert_count FROM runtime.task WHERE uid = '{task}'"
    ) == [(2,)]


async def test_an_assigned_task_raises_no_alert_and_assigning_resets_the_count(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-3")
    await seeded(db)
    scope = await owning_tenant(db, case)
    await db.exec_driver_sql("UPDATE config.task_type SET business_hours_only = false")
    task = await credit_task(db, case)
    await age(db, task, 5)
    assert (await sweep(db))[0] == 1
    async with build_client(
        db,
        actor=CREDIT_LEAD,
        scope=scope,
        permissions=ALL_PERMISSIONS | {"task.reassign"},
        also_permitted=PEOPLE,
    ) as lead:
        listed = {t["task_id"]: t for t in (await lead.get("/tasks")).json()}
        assert listed[task]["task_type"] == "credit_review"
        assert listed[task]["unassigned_alert_count"] == 1
        response = await lead.post(
            f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST}
        )
        assert response.status_code == 200, response.text
        assert response.json()["unassigned_alert_count"] == 0
    await age(db, task, 50)
    assert await sweep(db) == (0, 0)


async def test_a_task_goes_back_to_the_lead_when_its_assignee_is_disabled(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-4")
    await seeded(db)
    task = await credit_task(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}', lead_assigned = true "
        f"WHERE uid = '{task}'"
    )
    assert await sweep(db) == (0, 0), "an active specialist keeps the task"
    await db.exec_driver_sql(
        f"UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid = '{CREDIT_SPECIALIST}'"
    )
    assert (await sweep(db))[1] == 1
    assert await rows(db, f"SELECT for_user_uid FROM runtime.task WHERE uid = '{task}'") == [
        (None,)
    ]


async def test_a_task_goes_back_to_the_lead_when_the_assignee_loses_the_role(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-5")
    await seeded(db)
    task = await credit_task(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}', lead_assigned = true "
        f"WHERE uid = '{task}'"
    )
    await db.exec_driver_sql(
        f"DELETE FROM onboard.user_group WHERE user_uid = '{CREDIT_SPECIALIST}'"
    )
    assert (await sweep(db))[1] == 1


async def test_the_configurator_lists_and_changes_task_types(
    db: AsyncConnection,  # noqa: F811
) -> None:
    await seeded(db)
    async with build_client(db, actor=PORTAL_ADMIN, also_permitted=PEOPLE) as admin:
        listed = (await admin.get("/configurator/task-types")).json()
        assert "credit_review" in {t["code"] for t in listed}
        body = {
            "name": "Credit review",
            "department": "credit",
            "match_title": "Credit review%",
            "assign_within_minutes": 60,
            "repeat_every_minutes": 120,
            "business_hours_only": False,
            "enabled": True,
        }
        put = await admin.put("/configurator/task-types/credit_review", json=body)
        assert put.status_code == 200, put.text
        assert put.json()["assign_within_minutes"] == 60
        bad = await admin.put(
            "/configurator/task-types/x_type", json={**body, "department": "onboarding"}
        )
        assert bad.status_code == 422
        zero = await admin.put(
            "/configurator/task-types/x_type", json={**body, "assign_within_minutes": 0}
        )
        assert zero.status_code == 422
    assert await rows(
        db, "SELECT action FROM config.config_change_log WHERE table_name = 'task_type'"
    ) == [("update",)]


async def test_a_task_given_by_round_robin_is_not_taken_back_by_the_sweep(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-6")
    await seeded(db)
    task = await credit_task(db, case)
    # given to a person who does not hold the specialist role, but not by a lead
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_LEAD}' WHERE uid = '{task}'"
    )
    assert await sweep(db) == (0, 0)
    assert await rows(db, f"SELECT for_user_uid::text FROM runtime.task WHERE uid = '{task}'") == [
        (CREDIT_LEAD,)
    ]


async def test_a_task_put_back_in_the_lead_queue_gets_a_new_sla_clock(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "008-type-7")
    await seeded(db)
    await db.exec_driver_sql("UPDATE config.task_type SET business_hours_only = false")
    task = await credit_task(db, case)
    await age(db, task, 30)  # created long ago: it would be late at once
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}', lead_assigned = true "
        f"WHERE uid = '{task}'"
    )
    await db.exec_driver_sql(
        f"DELETE FROM onboard.user_group WHERE user_uid = '{CREDIT_SPECIALIST}'"
    )
    assert (await sweep(db))[1] == 1
    assert (await sweep(db))[0] == 0, "the wait starts again when the task is put back"
