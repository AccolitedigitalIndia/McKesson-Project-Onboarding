"""The department case view templates an administrator edits (moved here from the runner's tests).

The default templates are seeded by each test (the workflow release does it for real). Each test
runs in a savepoint that is rolled back.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import ALL_PERMISSIONS, build_client, rows
from testing.seed_defaults import seed_defaults

MANAGE = "roles.manage"


async def test_an_administrator_saves_and_publishes_a_template_and_the_runner_reads_it(
    runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    await seed_defaults(db)
    async with build_client(db, granted=ALL_PERMISSIONS | {MANAGE}) as admin:
        await _as_administrator(admin, runner, db)


async def _as_administrator(
    admin: httpx.AsyncClient, runner: httpx.AsyncClient, db: AsyncConnection
) -> None:
    detail = (await admin.get("/case-views/credit")).json()
    assert detail["draft"] is None and detail["published"]["version_no"] == 1
    keys = {f["key"] for f in detail["addable_fields"]}
    assert "dea_number" not in keys, "personal data cannot be added"
    put = await admin.put(
        "/case-views/credit/draft",
        json={
            "name": "Credit",
            "header_fields": ["customer_name", "status"],
            "fields": ["services"],
        },
    )
    assert put.status_code == 200, put.text
    assert put.json()["version_no"] == 2 and put.json()["status"] == "draft"
    published = await admin.post("/case-views/credit/publish")
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert (await admin.post("/case-views/credit/publish")).status_code == 409
    # what the runner builds a case view from: the published template of the role
    read = await runner.get("/case-view-templates", params={"roles": "credit.team_lead"})
    assert read.status_code == 200, read.text
    assert "services" in read.text and "customer_name" in read.text
    assert await rows(
        db,
        "SELECT action FROM config.config_change_log WHERE table_name = 'case_view_template' "
        "ORDER BY created_at",
    ) == [("update",), ("publish",)]
    assert await rows(
        db,
        "SELECT version_no, status FROM config.case_view_template WHERE code = 'credit' "
        "ORDER BY version_no",
    ) == [(1, "superseded"), (2, "published")]


async def test_sensitive_fields_unknown_headers_and_missing_permission_are_refused(
    db: AsyncConnection,
) -> None:
    await seed_defaults(db)
    ok = {"name": "Credit", "header_fields": ["status"], "fields": []}
    async with build_client(db, granted=ALL_PERMISSIONS | {MANAGE}) as admin:
        for patch in (
            {"fields": ["dea_number"]},  # personal data
            {"fields": ["lexisnexis_result"]},  # confidential
            {"fields": ["no_such_field"]},
            {"header_fields": ["secret"]},
            {"fields": ["services", "services"]},
        ):
            r = await admin.put("/case-views/credit/draft", json={**ok, **patch})
            assert r.status_code == 422, (patch, r.text)
        assert (await admin.put("/case-views/nope/draft", json=ok)).status_code == 404
    # a person without roles.manage (a department lead) is refused
    async with build_client(db, granted=ALL_PERMISSIONS) as lead:
        assert (await lead.put("/case-views/credit/draft", json=ok)).status_code == 403
        assert (await lead.get("/case-views")).status_code == 403
