"""Task types through the Configurator: listed, made or changed live, and what it refuses.
Everything runs in a transaction that is rolled back."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import rows

BODY = {
    "name": "Credit review",
    "department": "credit",
    "match_title": "Credit review%",
    "assign_within_minutes": 60,
    "repeat_every_minutes": 120,
    "business_hours_only": False,
    "enabled": True,
}


async def test_the_configurator_lists_and_changes_task_types(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    put = await client.put("/configurator/task-types/credit_review", json=BODY)
    assert put.status_code == 200, put.text
    assert put.json()["assign_within_minutes"] == 60
    listed = (await client.get("/configurator/task-types")).json()
    assert "credit_review" in {t["code"] for t in listed}
    again = await client.put(
        "/configurator/task-types/credit_review", json={**BODY, "assign_within_minutes": 90}
    )
    assert again.status_code == 200 and again.json()["assign_within_minutes"] == 90


async def test_a_task_type_of_an_unknown_department_or_a_zero_wait_is_refused(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    bad = await client.put(
        "/configurator/task-types/x_type", json={**BODY, "department": "onboarding"}
    )
    assert bad.status_code == 422
    zero = await client.put(
        "/configurator/task-types/x_type", json={**BODY, "assign_within_minutes": 0}
    )
    assert zero.status_code == 422
    assert await rows(db, "SELECT code FROM config.task_type WHERE code = 'x_type'") == []


async def test_a_change_to_a_task_type_is_written_to_the_change_log(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    put = await client.put("/configurator/task-types/credit_review", json=BODY)
    assert put.status_code == 200, put.text
    logged = await rows(
        db, "SELECT action FROM config.config_change_log WHERE table_name = 'task_type'"
    )
    assert logged and logged[-1][0] in {"insert", "update"}
