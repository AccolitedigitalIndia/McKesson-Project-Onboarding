"""AC8: when a staff member's access is removed, their open cases lose their owner.

A case with no owner is the Onboarding Team Lead's (the staff cases README). The rule for who may
own a case is the one ``assign_owner`` enforces, and ``release_unqualified_owners`` takes the case
from an owner who no longer meets it: an active internal user with an active role in the case's own
tenant. Runs in one rolled-back transaction, like ``test_workflow_v2.py``, and uses its fixtures.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from sqlalchemy.ext.asyncio import AsyncConnection

from app.errors import ApiError
from app.repository.intake import CaseRef, IntakeRepository, ReleasedCase
from app.runtime.owner_release import release_cases_of_lost_owners
from itests.helpers import client, db, rows, sessions  # noqa: F401  (fixtures)
from itests.test_evaluation import begin
from itests.test_workflow_v2 import ASSIGN, OWNER, answer, hibcc_has_a_hin, released  # noqa: F401

PS = str(PROVIDER_SOLUTIONS_TENANT_UID)
SES = "00000000-0000-0000-0000-000000030000"
SPECIALIST = "onboarding.specialist"
TEAM_LEAD = "onboarding.team_lead"


async def staff(
    db: AsyncConnection,  # noqa: F811
    n: int,
    *,
    tenants: tuple[str, ...] = (PS,),
    roles: dict[str, tuple[str, ...]] | None = None,
    status: str = "active",
) -> str:
    """An internal user, a member of ``tenants``, holding ``roles`` (tenant -> role names)."""
    uid = f"00000000-0000-0000-0002-0000000002{n:02d}"
    await db.exec_driver_sql(
        'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
        f"VALUES ('{uid}', 'internal', 'owner{n}@example.invalid', 'Owner {n} (test)', '{status}')"
    )
    for tenant in tenants:
        await db.exec_driver_sql(
            f"INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES ('{uid}', '{tenant}')"
        )
    for tenant, names in (roles if roles is not None else {PS: (SPECIALIST,)}).items():
        for name in names:
            await db.exec_driver_sql(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                f"SELECT '{uid}', uid, '{tenant}' FROM onboard.auth_group "
                f"WHERE group_name = '{name}'"
            )
    return uid


async def owned_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    opp: str,
    owner: str | None,
    *,
    status: str = "active",
    tenant: str = PS,
) -> str:
    """A case worked by ``tenant``, owned by ``owner``, in ``status``."""
    case = await begin(client, opp)
    owner_sql = f"'{owner}'" if owner else "NULL"
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET owner_user_uid = {owner_sql}, "
        f"status = '{status}', owning_tenant_uid = '{tenant}' WHERE uid = '{case}'"
    )
    return case


async def owner_of(db: AsyncConnection, case: str) -> str | None:  # noqa: F811
    found = await rows(
        db, f"SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = '{case}'"
    )
    return None if found[0][0] is None else str(found[0][0])


async def _tenant_of(db: AsyncConnection, case: str) -> uuid.UUID:  # noqa: F811
    return uuid.UUID(
        str(
            (
                await rows(
                    db, f"SELECT tenant_uid FROM runtime.onboarding_case WHERE uid = '{case}'"
                )
            )[0][0]
        )
    )


async def release(db: AsyncConnection) -> list[ReleasedCase]:  # noqa: F811
    async with sessions(db)() as session:
        released = await IntakeRepository(session).release_unqualified_owners()
        await session.commit()  # the repository does not: its caller does
        return released


async def test_a_disabled_owner_loses_the_open_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 1, status="disabled")
    case = await owned_case(client, db, "rel-1", owner)
    assert await release(db) == [ReleasedCase(uuid.UUID(case), uuid.UUID(owner), uuid.UUID(PS))]
    assert await owner_of(db, case) is None


async def test_an_owner_with_no_role_row_in_the_cases_tenant_loses_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 2)
    case = await owned_case(client, db, "rel-2", owner)
    assert await release(db) == []  # holds a role: stays
    await db.exec_driver_sql(f"DELETE FROM onboard.user_group WHERE user_uid = '{owner}'")
    assert [r.case_uid for r in await release(db)] == [uuid.UUID(case)]
    assert await owner_of(db, case) is None


async def test_an_owner_with_a_second_role_in_the_tenant_keeps_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 3, roles={PS: (SPECIALIST, TEAM_LEAD)})
    case = await owned_case(client, db, "rel-3", owner)
    await db.exec_driver_sql(
        f"DELETE FROM onboard.user_group WHERE user_uid = '{owner}' AND group_uid = "
        f"(SELECT uid FROM onboard.auth_group WHERE group_name = '{TEAM_LEAD}')"
    )
    assert await release(db) == []
    assert await owner_of(db, case) == owner


async def test_only_the_tenant_that_lost_the_role_is_released(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 4, tenants=(PS, SES), roles={PS: (SPECIALIST,)})
    kept = await owned_case(client, db, "rel-4a", owner, tenant=PS)
    lost = await owned_case(client, db, "rel-4b", owner, tenant=SES)
    assert [r.case_uid for r in await release(db)] == [uuid.UUID(lost)]
    assert await owner_of(db, kept) == owner
    assert await owner_of(db, lost) is None


async def test_a_deactivated_role_counts_as_no_role(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 5)
    case = await owned_case(client, db, "rel-5", owner)
    await db.exec_driver_sql(
        f"UPDATE onboard.auth_group SET is_active = false WHERE group_name = '{SPECIALIST}'"
    )
    assert [r.case_uid for r in await release(db)] == [uuid.UUID(case)]
    assert await owner_of(db, case) is None


@pytest.mark.parametrize(
    ("status", "released"),
    [("on_hold", True), ("postponed", True), ("complete", False), ("cancelled", False)],
)
async def test_open_cases_are_released_and_closed_ones_are_not(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    status: str,
    released: bool,
) -> None:
    owner = await staff(db, 6, status="disabled")
    case = await owned_case(client, db, f"rel-6-{status}", owner, status=status)
    assert bool(await release(db)) is released
    assert await owner_of(db, case) == (None if released else owner)


async def test_a_second_call_releases_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 7, status="disabled")
    await owned_case(client, db, "rel-7", owner)
    assert len(await release(db)) == 1
    assert await release(db) == []


async def test_a_case_with_no_owner_is_left_alone(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    await owned_case(client, db, "rel-8", None)
    assert await release(db) == []


async def test_assign_owner_refuses_a_user_whose_only_role_is_in_another_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A member of both tenants with a role only in SES must not be given a Provider Solutions
    case: the release would take it back at once."""
    user = await staff(db, 9, tenants=(PS, SES), roles={SES: (SPECIALIST,)})
    case = await owned_case(client, db, "rel-9", None, tenant=PS)
    async with sessions(db)() as session:
        with pytest.raises(ApiError) as refused:
            await IntakeRepository(session).assign_owner(
                CaseRef(uuid.UUID(case), uuid.UUID(PS)), uuid.UUID(user)
            )
    assert refused.value.code == "owner_not_allowed"


async def test_ac8_an_owner_losing_access_returns_the_case_to_the_team_lead(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The seeded Onboarding Specialist is named owner through the real assign task, then loses
    access (disabled). One scheduler step later the case has no owner, which makes it the Team
    Lead's, and another specialist can be named in their place."""
    case = await released(client, db, "rel-ac8")
    named = await answer(client, db, case, ASSIGN, "assign", owner_user_uid=OWNER)
    assert named.status_code == 200, named.text
    assert await owner_of(db, case) == OWNER
    assert await release_cases_of_lost_owners(sessions(db)) == 0  # still has access: keeps it

    await db.exec_driver_sql(
        f"UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid = '{OWNER}'"
    )
    assert await release_cases_of_lost_owners(sessions(db)) == 1
    assert await owner_of(db, case) is None

    replacement = await staff(db, 20)
    async with sessions(db)() as session:
        await IntakeRepository(session).assign_owner(
            CaseRef(uuid.UUID(case), await _tenant_of(db, case)), uuid.UUID(replacement)
        )
        await session.commit()
    assert await owner_of(db, case) == replacement
