"""Staff task assignment and who sees what (``app.visibility``).

A department task goes to the department's team lead, who assigns it to a specialist. A person sees
the tasks and cases ``app.visibility`` allows, inside their tenant scope; anything
else is a 404, the same as one that does not exist. The test users are the ones of
``itests/db/006_staff_users.sql`` (members of Provider Solutions, one role each).

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid

import httpx
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import (  # noqa: F401  (fixtures)
    ALL_PERMISSIONS,
    build_client,
    client,
    db,
    one,
    rows,
)
from itests.test_evaluation import begin
from itests.test_tasks import make_task

ONBOARDING_SPECIALIST = "00000000-0000-0000-0002-000000000101"
ONBOARDING_LEAD = "00000000-0000-0000-0002-000000000102"
CREDIT_SPECIALIST = "00000000-0000-0000-0002-000000000103"
MDM_SPECIALIST = "00000000-0000-0000-0002-000000000104"
PORTAL_ADMIN = "00000000-0000-0000-0002-000000000109"
CREDIT_LEAD = "00000000-0000-0000-0002-000000000110"
MDM_LEAD = "00000000-0000-0000-0002-000000000111"
PEOPLE = frozenset(
    {
        ONBOARDING_SPECIALIST,
        ONBOARDING_LEAD,
        CREDIT_SPECIALIST,
        MDM_SPECIALIST,
        PORTAL_ADMIN,
        CREDIT_LEAD,
        MDM_LEAD,
    }
)
CREDIT_LEAD_ROLE = "credit.team_lead"


# the people who hold ``case.view_all_in_tenant`` (VIS_0001 maps it to these two roles)
VIEW_ALL = frozenset({ONBOARDING_LEAD, PORTAL_ADMIN})


def as_person(db: AsyncConnection, person: str, scope: str) -> httpx.AsyncClient:  # noqa: F811
    """A client for one of the test people with every permission (the roles decide), and the
    view-all permission for the two who hold it."""
    return build_client(
        db,
        actor=person,
        scope=scope,
        permissions=ALL_PERMISSIONS
        | {"task.reassign"}
        | ({VIEW_ALL_IN_TENANT} if person in VIEW_ALL else set()),
        also_permitted=PEOPLE,
    )


async def owning_tenant(db: AsyncConnection, case: str) -> str:  # noqa: F811
    return str(
        await one(db, f"SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = '{case}'")
    )


async def own(db: AsyncConnection, case: str, person: str) -> None:  # noqa: F811
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET owner_user_uid = '{person}' WHERE uid = '{case}'"
    )


async def listed(c: httpx.AsyncClient) -> set[str]:
    response = await c.get("/tasks")
    assert response.status_code == 200, response.text
    return {t["task_id"] for t in response.json()}


async def test_a_department_task_waits_in_the_leads_queue_until_it_is_assigned(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-1")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    async with (
        as_person(db, CREDIT_LEAD, scope) as lead,
        as_person(db, CREDIT_SPECIALIST, scope) as specialist,
        as_person(db, MDM_LEAD, scope) as other_lead,
    ):
        assert task in await listed(lead), "the department's lead sees its tasks"
        assert task not in await listed(specialist), "a specialist sees only what is assigned"
        assert task not in await listed(other_lead), "another department's lead does not"
        response = await lead.post(
            f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST}
        )
        assert response.status_code == 200, response.text
        assert response.json()["assigned_to"] == CREDIT_SPECIALIST
        assert task in await listed(specialist)
        assert task in await listed(lead)
        assert task not in await listed(other_lead)
    assert await rows(
        db,
        f"SELECT for_user_uid::text, updated_by::text FROM runtime.task WHERE uid = '{task}'",
    ) == [(CREDIT_SPECIALIST, CREDIT_LEAD)]


async def test_an_assigned_task_is_seen_by_its_person_the_lead_the_owner_and_full_view_roles(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-2")
    scope = await owning_tenant(db, case)
    await own(db, case, ONBOARDING_SPECIALIST)
    task = await make_task(db, case, event_type=None, role=CREDIT_LEAD_ROLE)
    async with as_person(db, CREDIT_LEAD, scope) as lead:
        assert (
            await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST})
        ).status_code == 200
    for person, sees in (
        (CREDIT_SPECIALIST, True),
        (CREDIT_LEAD, True),
        (ONBOARDING_SPECIALIST, True),  # the case owner
        (ONBOARDING_LEAD, True),
        (PORTAL_ADMIN, True),
        (MDM_SPECIALIST, False),
        (MDM_LEAD, False),
    ):
        async with as_person(db, person, scope) as c:
            assert (task in await listed(c)) is sees, person


async def test_an_onboarding_specialist_sees_only_the_cases_they_own(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    mine, theirs = await begin(client, "006-assign-3"), await begin(client, "006-assign-4")
    scope = await owning_tenant(db, mine)
    await own(db, mine, ONBOARDING_SPECIALIST)
    my_task = await make_task(db, mine, event_type=None, role="onboarding.specialist")
    other_task = await make_task(db, theirs, event_type=None, role="onboarding.specialist")
    async with as_person(db, ONBOARDING_SPECIALIST, scope) as specialist:
        assert await listed(specialist) == {my_task}
        assert (await specialist.get(f"/onboardings/{mine}/milestones")).status_code == 200
        assert (await specialist.get(f"/onboardings/{theirs}/milestones")).status_code == 404
        approve = await specialist.post(f"/tasks/{other_task}/approve", json={"actor": "x"})
        assert approve.status_code == 404, "another case's task is not even acknowledged"
    async with as_person(db, ONBOARDING_LEAD, scope) as lead:
        assert {my_task, other_task} <= await listed(lead), "the lead sees every case of the tenant"
        assert (await lead.get(f"/onboardings/{theirs}/milestones")).status_code == 200


async def test_a_department_user_opens_only_the_cases_that_have_a_task_for_their_department(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    reached, not_reached = await begin(client, "006-assign-5"), await begin(client, "006-assign-6")
    scope = await owning_tenant(db, reached)
    await make_task(db, reached, event_type=None, role="credit.specialist")
    async with as_person(db, CREDIT_SPECIALIST, scope) as specialist:
        # no task assigned to them, but the case has one for their department
        assert (await specialist.get(f"/onboardings/{reached}/milestones")).status_code == 200
        assert (await specialist.get(f"/onboardings/{not_reached}/milestones")).status_code == 404
    async with as_person(db, MDM_SPECIALIST, scope) as other_department:
        assert (await other_department.get(f"/onboardings/{reached}/milestones")).status_code == 404


async def test_only_the_departments_team_lead_may_assign(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-7")
    scope = await owning_tenant(db, case)
    await own(db, case, ONBOARDING_SPECIALIST)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    body = {"assigned_user_uid": CREDIT_SPECIALIST}
    for person in (ONBOARDING_SPECIALIST, MDM_LEAD, CREDIT_SPECIALIST, PORTAL_ADMIN):
        async with as_person(db, person, scope) as c:
            denied = await c.post(f"/tasks/{task}/assign", json=body)
            assert denied.status_code in (403, 404), (person, denied.text)
    assert await one(db, f"SELECT for_user_uid FROM runtime.task WHERE uid = '{task}'") is None


async def test_the_assignee_must_be_an_active_specialist_of_the_department(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-8")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    async with as_person(db, CREDIT_LEAD, scope) as lead:
        for wrong in (MDM_SPECIALIST, ONBOARDING_LEAD, str(uuid.uuid4())):
            response = await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": wrong})
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "assignee_not_allowed"


async def test_a_task_that_is_not_a_department_task_cannot_be_assigned(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-9")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="bd.sales_ae")
    async with as_person(db, ONBOARDING_LEAD, scope) as lead:
        response = await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": None})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "task_not_assignable"


async def test_a_lead_can_put_a_task_back_in_the_queue_and_a_done_task_cannot_be_assigned(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-10")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    async with (
        as_person(db, CREDIT_LEAD, scope) as lead,
        as_person(db, CREDIT_SPECIALIST, scope) as specialist,
    ):
        await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST})
        assert task in await listed(specialist)
        back = await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": None})
        assert back.status_code == 200 and back.json()["assigned_to"] is None
        assert task not in await listed(specialist)
        assert await rows(
            db,
            f"SELECT for_user_uid FROM runtime.task WHERE uid = '{task}'",
        ) == [(None,)]
        done = await lead.post(f"/tasks/{task}/approve", json={"actor": "x"})
        assert done.status_code == 200, done.text
        late = await lead.post(
            f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST}
        )
        assert late.status_code == 409


async def test_a_person_outside_the_tenant_scope_sees_nothing_even_with_the_right_role(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-assign-11")
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    elsewhere = str(uuid.uuid4())
    async with as_person(db, CREDIT_LEAD, elsewhere) as lead:
        assert task not in await listed(lead)
        assert (
            await lead.post(f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST})
        ).status_code == 404
        assert (await lead.get(f"/onboardings/{case}/milestones")).status_code == 404
