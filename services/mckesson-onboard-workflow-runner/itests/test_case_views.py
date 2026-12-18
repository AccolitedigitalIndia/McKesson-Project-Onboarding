"""The department case view and the admin routes that edit its templates.

The default templates are seeded by each test (the workflow release does it for real). People are
the test users of ``itests/db/006_staff_users.sql``; each test runs in a rolled-back savepoint.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import (  # noqa: F401  (fixtures)
    ALL_PERMISSIONS,
    build_client,
    client,
    db,
    rows,
)
from itests.test_evaluation import begin
from itests.test_task_visibility import (
    CREDIT_LEAD,
    CREDIT_SPECIALIST,
    MDM_SPECIALIST,
    ONBOARDING_LEAD,
    PEOPLE,
    PORTAL_ADMIN,
    owning_tenant,
)
from itests.test_tasks import make_task
from itests.test_tenant_scope import _dead_letter
from testing.seed_defaults import seed_defaults

MANAGE = "roles.manage"


async def seeded(db: AsyncConnection) -> None:  # noqa: F811
    """The default views, as TASK_0004 seeds them (the data fields exist by now)."""
    await seed_defaults(db)


def person(db: AsyncConnection, who: str, scope: str, manage: bool = False) -> httpx.AsyncClient:  # noqa: F811
    permissions = ALL_PERMISSIONS | {"task.reassign"}
    permissions = permissions | {MANAGE} if manage else permissions - {MANAGE}
    return build_client(
        db, actor=who, scope=scope, permissions=frozenset(permissions), also_permitted=PEOPLE
    )


async def test_a_department_user_gets_only_the_fields_of_their_template(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-1")
    await seeded(db)
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}' WHERE uid = '{task}'"
    )
    async with person(db, CREDIT_SPECIALIST, scope) as c:
        response = await c.get(f"/cases/{case}/view")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "department"
    assert body["template_code"] == "credit"
    assert set(body["header"]) == {
        "customer_name",
        "case_id",
        "status",
        "opportunity",
        "own_progress",
    }
    assert body["header"]["own_progress"] == {"done": 0, "total": 1}
    assert [f["key"] for f in body["fields"]] == ["location_count", "services"]


async def test_a_department_user_without_a_task_of_their_department_cannot_open_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-2")
    await seeded(db)
    scope = await owning_tenant(db, case)
    await make_task(db, case, event_type=None, role="credit.specialist")
    async with person(db, MDM_SPECIALIST, scope) as c:
        assert (await c.get(f"/cases/{case}/view")).status_code == 404


async def test_the_onboarding_lead_and_the_admin_get_the_full_mode(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-3")
    await seeded(db)
    scope = await owning_tenant(db, case)
    for who in (ONBOARDING_LEAD, PORTAL_ADMIN):
        async with person(db, who, scope) as c:
            response = await c.get(f"/cases/{case}/view")
        assert response.status_code == 200, response.text
        assert response.json()["mode"] == "full"
        assert "own_progress" not in response.json()["header"]


async def test_an_administrator_saves_and_publishes_a_template_and_the_view_follows(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-4")
    await seeded(db)
    scope = await owning_tenant(db, case)
    await make_task(db, case, event_type=None, role="credit.team_lead")
    async with person(db, PORTAL_ADMIN, scope, manage=True) as admin:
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
    async with person(db, CREDIT_LEAD, scope) as lead:
        body = (await lead.get(f"/cases/{case}/view")).json()
    assert set(body["header"]) == {"customer_name", "status"}
    assert [f["key"] for f in body["fields"]] == ["services"]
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
    db: AsyncConnection,  # noqa: F811
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-5")
    await seeded(db)
    scope = await owning_tenant(db, case)
    ok = {"name": "Credit", "header_fields": ["status"], "fields": []}
    async with person(db, PORTAL_ADMIN, scope, manage=True) as admin:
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
    async with person(db, CREDIT_LEAD, scope) as lead:  # not an administrator
        assert (await lead.put("/case-views/credit/draft", json=ok)).status_code == 403
        assert (await lead.get("/case-views")).status_code == 403


async def test_a_person_in_two_departments_sees_the_fields_of_both_templates(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-5")
    await seeded(db)
    scope = await owning_tenant(db, case)
    await db.exec_driver_sql(
        "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
        "SELECT ug.user_uid, m.uid, ug.tenant_uid FROM onboard.user_group ug "
        "JOIN onboard.auth_group c ON c.uid = ug.group_uid AND c.group_name = 'credit.specialist' "
        f"JOIN onboard.auth_group m ON m.group_name = 'mdm.specialist' "
        f"WHERE ug.user_uid = '{CREDIT_SPECIALIST}' ON CONFLICT DO NOTHING"
    )
    task = await make_task(db, case, event_type=None, role="mdm.specialist")
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}' WHERE uid = '{task}'"
    )
    async with person(db, CREDIT_SPECIALIST, scope) as c:
        response = await c.get(f"/cases/{case}/view")
    assert response.status_code == 200, response.text
    body = response.json()
    keys = {f["key"] for f in body["fields"]}
    assert {"location_count", "services"} <= keys  # credit
    assert "sap_account_number" in keys or "ship_to_confirmed" in keys  # mdm
    assert body["header"]["own_progress"]["total"] == 1


async def test_a_department_lead_retries_only_the_actions_of_a_case_they_may_see(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "007-view-6")
    await seeded(db)
    scope = await owning_tenant(db, case)
    action = await _dead_letter(db, case)
    async with person(db, CREDIT_LEAD, scope) as lead:
        # task.reassign is enough for the permission, but the case has no credit task
        assert (await lead.post(f"/outbox/{action}/retry")).status_code == 404
        await make_task(db, case, event_type=None, role="credit.specialist")
        assert (await lead.post(f"/outbox/{action}/retry")).status_code == 200
