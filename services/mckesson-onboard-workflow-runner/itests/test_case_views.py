"""The department case view and the admin routes that edit its templates.

The default templates are seeded by each test (the workflow release does it for real). People are
the test users of ``itests/db/006_staff_users.sql``; each test runs in a rolled-back savepoint.
"""

from __future__ import annotations

import httpx
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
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
    VIEW_ALL,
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
    if who in VIEW_ALL:  # the two people who hold the view-all permission (VIS_0001)
        permissions = permissions | {VIEW_ALL_IN_TENANT}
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
    # the HIN, lookups and notes of the detail are for the full view (a lead, an admin, the owner)
    assert not body.get("detail")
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
