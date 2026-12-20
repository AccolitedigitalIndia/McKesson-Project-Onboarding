"""The Configurator's edit, draft and approval rules, over the seeded V2 workflow.

Everything runs in a transaction that is rolled back (see ``itests.helpers``).
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import ALL_PERMISSIONS, TEST_ACTOR, build_client, one

PUBLISHED = "v.status = 'published'"

# route -> (table's SQL for one row uid in a published version, a valid body)
CASES = {
    "steps": (
        f"SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v "
        f"ON v.uid = s.workflow_version_uid WHERE {PUBLISHED} LIMIT 1",
        {"name": "Renamed"},
    ),
    "dependencies": (
        f"SELECT d.uid FROM config.dependency d JOIN config.workflow_step s "
        f"ON s.uid = d.workflow_step_uid JOIN config.workflow_version v "
        f"ON v.uid = s.workflow_version_uid WHERE {PUBLISHED} LIMIT 1",
        {"label": "Renamed"},
    ),
    "actions": (
        f"SELECT a.uid FROM config.workflow_step_action a JOIN config.workflow_step s "
        f"ON s.uid = a.workflow_step_uid JOIN config.workflow_version v "
        f"ON v.uid = s.workflow_version_uid WHERE {PUBLISHED} LIMIT 1",
        {"position": 1},
    ),
    "facts": (
        f"SELECT f.uid FROM config.fact_definition f JOIN config.workflow_version v "
        f"ON v.uid = f.workflow_version_uid WHERE {PUBLISHED} LIMIT 1",
        {"label": "Renamed"},
    ),
}


@pytest.mark.parametrize("route", sorted(CASES))
async def test_a_published_version_is_refused_before_any_write(
    client: httpx.AsyncClient, db: AsyncConnection, route: str
) -> None:
    sql, body = CASES[route]
    uid = await one(db, sql)
    got = await client.patch(f"/configurator/{route}/{uid}", json=body)
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "not_a_draft"


@pytest.mark.parametrize("route", sorted(CASES))
async def test_an_unknown_row_is_a_404(client: httpx.AsyncClient, route: str) -> None:
    missing = "00000000-0000-0000-0000-00000000dead"
    got = await client.patch(f"/configurator/{route}/{missing}", json=CASES[route][1])
    assert got.status_code == 404


async def test_a_row_of_a_draft_can_be_changed(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    made = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert made.status_code == 200, made.text
    draft = made.json()["version_id"]
    step = await one(
        db, f"SELECT uid FROM config.workflow_step WHERE workflow_version_uid = '{draft}' LIMIT 1"
    )
    got = await client.patch(f"/configurator/steps/{step}", json={"name": "A new name"})
    assert got.status_code == 200, got.text
    assert got.json()["changed"] == ["name"]
    assert await one(db, f"SELECT name FROM config.workflow_step WHERE uid = '{step}'") == (
        "A new name"
    )


async def test_asking_for_a_draft_twice_gives_the_same_draft(client: httpx.AsyncClient) -> None:
    first = await client.post("/configurator/workflows/onboarding_v2/draft")
    second = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert first.json()["created"] is True and second.json()["created"] is False
    assert first.json()["version_id"] == second.json()["version_id"]
    assert (await client.post("/configurator/workflows/no_such/draft")).status_code == 404


async def test_the_author_cannot_approve_their_own_draft(client: httpx.AsyncClient) -> None:
    draft = (await client.post("/configurator/workflows/onboarding_v2/draft")).json()["version_id"]
    got = await client.post(f"/configurator/versions/{draft}/approve")
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "approver_is_author"


async def test_a_person_without_the_permission_is_refused_on_every_route(
    db: AsyncConnection,
) -> None:
    async with build_client(db, granted=frozenset()) as nobody:
        assert (await nobody.get("/configurator/workflows")).status_code == 403
        assert (await nobody.post("/configurator/workflows/onboarding_v2/draft")).status_code == 403
    async with build_client(db, granted=ALL_PERMISSIONS) as someone:
        someone.headers["X-Actor-Uid"] = (
            "00000000-0000-0000-0000-0000000000aa"  # not the stand-in's
        )
        assert (await someone.get("/configurator/workflows")).status_code == 403
    assert TEST_ACTOR  # the stand-in directory knows only this person


async def test_an_open_version_that_is_not_a_draft_is_a_409_with_its_id(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    """The draft route never hands back a version that cannot be edited (review finding)."""
    made = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert made.status_code == 200 and made.json()["status"] == "draft"
    version = made.json()["version_id"]
    await db.execute(
        text(f"UPDATE config.workflow_version SET status = 'in_review' WHERE uid = '{version}'")
    )
    again = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert again.status_code == 409, again.text
    error = again.json()["error"]
    assert error["code"] == "draft_in_review"
    assert version in error["message"] and "in_review" in error["message"]


async def test_junk_in_a_step_patch_is_refused_before_the_database(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    made = await client.post("/configurator/workflows/onboarding_v2/draft")
    draft = made.json()["version_id"]
    step = await one(
        db, f"SELECT uid FROM config.workflow_step WHERE workflow_version_uid = '{draft}' LIMIT 1"
    )
    for body in (
        {"documents": [{"anything": "x"}]},
        {"documents": [{"type": "w_9", "from_rule": "r"}]},
        {"documents": [{}]},
        {"who": ["Not Valid"]},
    ):
        got = await client.patch(f"/configurator/steps/{step}", json=body)
        assert got.status_code == 422, (body, got.text)
    fine = await client.patch(
        f"/configurator/steps/{step}", json={"documents": [{"type": "w_9"}], "who": ["customer"]}
    )
    assert fine.status_code == 200, fine.text
