"""AC8: when a staff member's access is removed, their open cases lose their owner.

A case with no owner is the Onboarding Team Lead's (the staff cases README). The rule for who may
own a case is the user-service's ``staff-check`` (an active internal user with an active role who
belongs to the case's own tenant), the one ``assign_owner`` enforces, and
``release_unqualified_owners`` asks the same question of each owner and takes the case from one who
no longer meets it. Runs in one rolled-back transaction, like ``test_workflow_v2.py``, and uses its
fixtures (``FakeUserService`` answers the staff-check from the same rows).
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
from itests.helpers import client, db, post, rows, sessions, start_event  # noqa: F401  (fixtures)
from itests.test_workflow_v2 import OWNER, hibcc_has_a_hin, released  # noqa: F401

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
    # a customer name of its own: the service refuses a second customer with the same name
    sent = await post(
        client,
        start_event(opp, tenant={"name": f"Release {opp}", "salesforce_account_id": f"001-{opp}"}),
    )
    assert sent.status_code == 202, sent.text
    case = str(sent.json()["onboarding_case_uid"])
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


async def test_only_the_tenant_the_owner_left_is_released(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    owner = await staff(db, 4, tenants=(PS,), roles={PS: (SPECIALIST,)})
    kept = await owned_case(client, db, "rel-4a", owner, tenant=PS)
    lost = await owned_case(client, db, "rel-4b", owner, tenant=SES)  # not a member of SES
    assert [r.case_uid for r in await release(db)] == [uuid.UUID(lost)]
    assert await owner_of(db, kept) == owner
    assert await owner_of(db, lost) is None


async def test_an_owner_with_a_role_in_another_tenant_keeps_a_case_they_are_a_member_of(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """Roles are added together over every tenant the person belongs to: a member of both tenants
    whose role was given in SES may own a Provider Solutions case, so it is not taken back."""
    owner = await staff(db, 10, tenants=(PS, SES), roles={SES: (SPECIALIST,)})
    case = await owned_case(client, db, "rel-10", owner, tenant=PS)
    assert await release(db) == []
    assert await owner_of(db, case) == owner


async def test_an_owner_the_user_service_cannot_answer_for_keeps_every_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A user-service outage is never read as "no longer qualifies": nothing is released."""
    from app.identity import use as use_identity
    from testing.fake_user_service import FakeUserService

    class Down(FakeUserService):
        async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
            raise RuntimeError("user-service unavailable")

    owner = await staff(db, 11, status="disabled")
    case = await owned_case(client, db, "rel-11", owner)
    use_identity(Down(db))
    with pytest.raises(RuntimeError):
        await release(db)
    assert await owner_of(db, case) == owner


async def test_one_owner_the_user_service_fails_for_does_not_block_the_others(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """An answer that cannot be had keeps that owner's cases; every other owner is still checked."""
    from app.identity import IdentityUnavailable
    from app.identity import use as use_identity
    from testing.fake_user_service import FakeUserService

    unreachable = await staff(db, 12, status="disabled")
    gone = await staff(db, 13, status="disabled")
    kept = await owned_case(client, db, "rel-12", unreachable)
    lost = await owned_case(client, db, "rel-13", gone)

    class Flaky(FakeUserService):
        async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
            if str(user_uid) == unreachable:
                raise IdentityUnavailable("down", transient=False)
            return await super().is_staff_of_tenant(user_uid, tenant_uid)

    use_identity(Flaky(db))
    assert [r.case_uid for r in await release(db)] == [uuid.UUID(lost)]
    assert await owner_of(db, kept) == unreachable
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


async def test_assign_owner_refuses_a_user_who_is_not_a_member_of_the_cases_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A user with a role who does not belong to the tenant must not be given its case: the
    release would take it back at once (it asks the same question)."""
    user = await staff(db, 9, tenants=(SES,), roles={SES: (SPECIALIST,)})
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
    """The system picks the seeded Onboarding Specialist as the owner of a released case (the
    "Assign the case" step, ``auto_assign_owner``), who then loses access (disabled). On the next
    pass the case has no owner, which makes it the Team Lead's, and another specialist can be named
    in their place."""
    case = await released(client, db, "rel-ac8")
    assert await owner_of(db, case) == OWNER  # the only specialist: picked by the workflow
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
