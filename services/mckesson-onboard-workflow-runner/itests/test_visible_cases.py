"""The cases a person may see (``GET /cases/visible``, ``app.visibility.visible_cases``).

A case is listed for a full-view role, for its owner, and for a person with a task on it (now or
once). Anyone else does not see it. Same fixtures and test users as ``test_task_visibility``.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import build_client, client, db  # noqa: F401  (fixtures)
from itests.test_evaluation import begin
from itests.test_task_visibility import (
    CREDIT_LEAD,
    CREDIT_SPECIALIST,
    MDM_SPECIALIST,
    ONBOARDING_LEAD,
    ONBOARDING_SPECIALIST,
    as_person,
    own,
    owning_tenant,
)
from itests.test_tasks import make_task


async def reasons_of(c: httpx.AsyncClient, *cases: str) -> dict[str, list[str]]:
    """The reasons the caller sees each of ``cases`` (a case they do not see is left out)."""
    response = await c.get("/cases/visible")
    assert response.status_code == 200, response.text
    return {r["case_id"]: r["reasons"] for r in response.json() if r["case_id"] in cases}


async def test_a_case_is_listed_for_full_view_roles_its_owner_and_the_people_with_a_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owned, tasked = await begin(client, "006-visible-1"), await begin(client, "006-visible-2")
    scope = await owning_tenant(db, owned)
    await own(db, owned, ONBOARDING_SPECIALIST)
    task = await make_task(db, tasked, event_type=None, role="credit.specialist")
    async with as_person(db, CREDIT_LEAD, scope) as lead:
        response = await lead.post(
            f"/tasks/{task}/assign", json={"assigned_user_uid": CREDIT_SPECIALIST}
        )
        assert response.status_code == 200, response.text
    both = (owned, tasked)

    async with as_person(db, ONBOARDING_LEAD, scope) as c:
        seen = await reasons_of(c, *both)
        assert set(seen) == set(both), "the Team Lead sees every case, with or without a task"
        assert all("full_view" in r for r in seen.values())

    async with as_person(db, ONBOARDING_SPECIALIST, scope) as c:
        seen = await reasons_of(c, *both)
        assert set(seen) == {owned}, "a specialist sees the cases they own"
        assert "owner" in seen[owned]

    async with as_person(db, CREDIT_LEAD, scope) as c:
        assert set(await reasons_of(c, *both)) == {tasked}, "the department's lead sees its case"

    async with as_person(db, CREDIT_SPECIALIST, scope) as c:
        seen = await reasons_of(c, *both)
        assert set(seen) == {tasked}, "the person the task is assigned to sees the case"
        assert "open_task" in seen[tasked]

    async with as_person(db, MDM_SPECIALIST, scope) as c:
        assert await reasons_of(c, *both) == {}, "a person with no task and no case sees none"


async def test_a_case_stays_listed_for_the_department_after_its_task_is_done(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-visible-3")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    await db.exec_driver_sql(f"UPDATE runtime.task SET status = 'done' WHERE uid = '{task}'")
    async with as_person(db, CREDIT_LEAD, scope) as c:
        assert (await reasons_of(c, case))[case] == ["task_history"]


async def ids_of(c: httpx.AsyncClient, **params: object) -> list[str]:
    response = await c.get("/cases/visible", params=params)
    assert response.status_code == 200, response.text
    return [r["case_id"] for r in response.json()]


async def test_a_case_of_another_tenant_and_an_empty_scope_list_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-visible-4")
    scope = await owning_tenant(db, case)
    foreign = str(uuid.uuid4())  # a tenant that owns nothing
    async with as_person(db, ONBOARDING_LEAD, scope) as own_tenant:
        assert case in await ids_of(own_tenant)
    async with as_person(db, ONBOARDING_LEAD, foreign) as other:
        assert case not in await ids_of(other), "a full-view role stays inside its tenants"
        assert case not in await ids_of(other, case_id=case)
    async with as_person(db, ONBOARDING_LEAD, "") as nothing:
        assert await ids_of(nothing) == [], "an empty scope is no case, never every case"


async def test_a_trashed_case_is_not_listed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-visible-5")
    scope = await owning_tenant(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET trashed_at = now() WHERE uid = '{case}'"
    )
    async with as_person(db, ONBOARDING_LEAD, scope) as c:
        assert case not in await ids_of(c)
        assert await ids_of(c, case_id=case) == []


async def test_pages_follow_one_stable_order_without_overlap_or_gap(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first = await begin(client, "006-visible-6")
    for key in ("007", "008"):
        await begin(client, f"006-visible-{key}")
    scope = await owning_tenant(db, first)
    async with as_person(db, ONBOARDING_LEAD, scope) as c:
        everything = await ids_of(c, limit=1000)
        assert len(everything) >= 3
        paged = [(await ids_of(c, limit=1, offset=i))[0] for i in range(3)]
        assert paged == everything[:3]
        assert len(set(paged)) == 3


async def test_one_case_can_be_asked_about_by_its_id(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case, other = await begin(client, "006-visible-9"), await begin(client, "006-visible-10")
    scope = await owning_tenant(db, case)
    async with as_person(db, ONBOARDING_LEAD, scope) as c:
        assert await ids_of(c, case_id=case) == [case]
        assert other not in await ids_of(c, case_id=case)


async def test_a_caller_without_the_view_permission_is_refused(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, permissions=frozenset()) as c:
        assert (await c.get("/cases/visible")).status_code == 403
