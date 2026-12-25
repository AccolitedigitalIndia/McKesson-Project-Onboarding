"""A task given to one person (round robin) is theirs to complete; the Team Lead can still do it.
A task given to no one is for its role.

The tasks are the ones the workflow made for the case once the customer signed in: the task to
invite secondary users stays open, and the test gives it to a person. Everything runs in a
rolled-back transaction.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import TEST_ACTOR, build_client, client, db  # noqa: F401  (fixtures)
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures and helpers)
    SECONDARY,
    hibcc_has_a_hin,
    rows,
    signed_in,
    task_id,
)

SPECIALIST = "00000000-0000-0000-0002-000000000101"  # another person than the test actor
ACT_ONLY = frozenset({"document.review", "queue.view_own"})  # may act on tasks, may not reassign


async def given_to(db: AsyncConnection, task: str, person: str | None) -> None:  # noqa: F811
    value = f"'{person}'" if person else "NULL"
    await db.exec_driver_sql(f"UPDATE runtime.task SET for_user_uid = {value} WHERE uid = '{task}'")


async def approve(db: AsyncConnection, task: str, permissions: frozenset[str]) -> httpx.Response:  # noqa: F811
    async with build_client(db, permissions=permissions) as staff:
        return await staff.post(f"/tasks/{task}/approve", json={"actor": "x", "answer": "added"})


async def test_someone_else_cannot_complete_a_task_given_to_a_person(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await signed_in(client, db, "ta-1")
    task = await task_id(db, case, SECONDARY)
    await given_to(db, task, SPECIALIST)

    refused = await approve(db, task, ACT_ONLY)

    assert refused.status_code == 403
    assert refused.json()["error"]["reference"]
    assert await rows(db, f"SELECT status FROM runtime.task WHERE uid = '{task}'") == [("open",)]


async def test_the_person_it_was_given_to_can_complete_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await signed_in(client, db, "ta-2")
    task = await task_id(db, case, SECONDARY)
    await given_to(db, task, TEST_ACTOR)  # the person the test client acts as

    assert (await approve(db, task, ACT_ONLY)).status_code == 200


async def test_someone_who_may_reassign_can_complete_it_for_the_person(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await signed_in(client, db, "ta-3")
    task = await task_id(db, case, SECONDARY)
    await given_to(db, task, SPECIALIST)

    stand_in = ACT_ONLY | {"task.reassign", "case.view_all_in_tenant"}
    assert (await approve(db, task, stand_in)).status_code == 200


async def test_a_task_given_to_no_one_is_refused_without_its_role(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await signed_in(client, db, "ta-4")
    task = await task_id(db, case, SECONDARY)

    assert (await approve(db, task, ACT_ONLY)).status_code == 403
    assert await rows(db, f"SELECT status FROM runtime.task WHERE uid = '{task}'") == [("open",)]


async def test_the_list_can_be_kept_to_one_persons_tasks(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await signed_in(client, db, "ta-5")
    mine = await task_id(db, case, SECONDARY)
    await given_to(db, mine, SPECIALIST)

    given = (await client.get("/tasks", params={"assigned_to": SPECIALIST})).json()
    nobody = (await client.get("/tasks", params={"assigned_to": str(uuid.uuid4())})).json()

    assert [t["task_id"] for t in given] == [mine]
    assert given[0]["assigned_to"] == SPECIALIST
    assert nobody == []
