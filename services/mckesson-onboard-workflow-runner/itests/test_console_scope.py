"""Who sees which case in the console APIs (ADR-0008).

The staff BFF sends the caller's tenants in ``X-Tenant-Scope``: the console lists and opens only the
cases their tenants own. A case of another tenant is, to them, a case that does not exist (404, the
same answer as a made-up id); a caller with no tenants sees nothing; a member of the super tenant
sees every case. Uses the fixtures of ``test_event_api``: a published workflow, each test in a
rolled-back savepoint.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.test_evaluation import begin
from itests.test_event_api import (  # noqa: F401  (fixtures)
    SUPER_SCOPE,
    build_client,
    event,
    post,
    start_event,
)

PS = "00000000-0000-0000-0000-000000020000"  # Provider Solutions, owns the cases of phase 1
SES = "00000000-0000-0000-0000-000000030000"  # another internal tenant


async def two_cases(db: AsyncConnection) -> tuple[str, str]:
    """A Provider Solutions case and an SES case (the console is for both to see, not to mix)."""
    async with build_client(db, console_api_enabled=True) as admin:
        ps_case, ses_case = (
            await begin(admin, "006-cscope-ps"),
            await begin(admin, "006-cscope-ses"),
        )
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET owning_tenant_uid = '{SES}' WHERE uid = '{ses_case}'"
    )
    return ps_case, ses_case


def listed(response: httpx.Response, key: str = "onboarding_id") -> set[str]:
    assert response.status_code == 200, response.text
    return {str(i[key]) for i in response.json()}


async def test_the_list_shows_only_the_cases_of_the_callers_tenants(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, ses_case = await two_cases(db)
    async with build_client(db, scope=PS, console_api_enabled=True) as ps_user:
        seen = listed(await ps_user.get("/cases"))
        assert ps_case in seen and ses_case not in seen
    async with build_client(db, scope=SES, console_api_enabled=True) as ses_user:
        seen = listed(await ses_user.get("/cases"))
        assert ses_case in seen and ps_case not in seen
    async with build_client(db, scope=f"{PS},{SES}", console_api_enabled=True) as both:
        assert {ps_case, ses_case} <= listed(await both.get("/cases"))


async def test_a_member_of_the_super_tenant_sees_every_case(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, ses_case = await two_cases(db)
    async with build_client(db, scope=SUPER_SCOPE, console_api_enabled=True) as admin:
        assert {ps_case, ses_case} <= listed(await admin.get("/cases"))


async def test_no_tenants_means_nothing_never_everything(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, _ = await two_cases(db)
    for scope in (None, "", "00000000-0000-0000-0000-0000000000aa"):  # no header, empty, a stranger
        async with build_client(db, scope=scope, console_api_enabled=True) as nobody:
            assert listed(await nobody.get("/cases")) == set()
            assert listed(await nobody.get("/inbox"), "inbox_uid") == set()
            assert listed(await nobody.get("/outbox"), "action_id") == set()
            assert (await nobody.get(f"/cases/{ps_case}")).status_code == 404


async def test_a_case_of_another_tenant_cannot_be_opened_and_looks_missing(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, ses_case = await two_cases(db)
    async with build_client(db, scope=PS, console_api_enabled=True) as ps_user:
        assert (await ps_user.get(f"/cases/{ps_case}")).status_code == 200
        foreign = await ps_user.get(f"/cases/{ses_case}")
        made_up = await ps_user.get(f"/cases/{uuid.uuid4()}")
        # the same answer as for an id that does not exist: another tenant's is not revealed
        assert foreign.status_code == made_up.status_code == 404
        assert foreign.json()["error"]["code"] == made_up.json()["error"]["code"]


async def test_the_inbox_and_the_outbox_show_only_the_callers_own_cases(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, ses_case = await two_cases(db)
    async with build_client(db, scope=PS, console_api_enabled=True) as ps_user:
        inbox = (await ps_user.get("/inbox")).json()
        assert inbox and {i["opportunity_id"] for i in inbox} == {"006-cscope-ps"}
        # asking for the other tenant's case by id is a 404, not an empty list
        assert (await ps_user.get("/inbox", params={"onboarding_id": ses_case})).status_code == 404
        assert (await ps_user.get("/outbox", params={"onboarding_id": ses_case})).status_code == 404
        assert (await ps_user.get("/inbox", params={"onboarding_id": ps_case})).status_code == 200
    async with build_client(db, scope=SUPER_SCOPE, console_api_enabled=True) as admin:
        everyone = {i["opportunity_id"] for i in (await admin.get("/inbox")).json()}
        assert {"006-cscope-ps", "006-cscope-ses"} <= everyone


async def test_a_case_of_another_tenant_cannot_be_trashed_restored_or_moved(
    db: AsyncConnection,  # noqa: F811
) -> None:
    ps_case, ses_case = await two_cases(db)
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET status = 'cancelled' "
        f"WHERE uid IN ('{ps_case}', '{ses_case}')"
    )
    async with build_client(db, scope=PS, console_api_enabled=True) as ps_user:
        for verb, body in (("trash", None), ("restore", None), ("move-time", {"days": 1})):
            response = await ps_user.post(f"/cases/{ses_case}/{verb}", json=body)
            assert response.status_code == 404, verb
        # the refused calls changed nothing
        trashed = (
            await db.exec_driver_sql(
                f"SELECT trashed_at FROM runtime.onboarding_case WHERE uid = '{ses_case}'"
            )
        ).scalar_one()
        assert trashed is None
        # and the caller's own case can be trashed
        assert (await ps_user.post(f"/cases/{ps_case}/trash")).status_code == 200


async def test_the_salesforce_id_check_does_not_name_a_customer_the_caller_may_not_see(
    db: AsyncConnection,  # noqa: F811
) -> None:
    _, _ = await two_cases(db)
    params: dict[str, Any] = {"id": "001-006-cscope-ses"}  # the id ``start_event`` gives the case
    async with build_client(db, scope=SES, console_api_enabled=True) as ses_user:
        mine = (await ses_user.get("/salesforce-id", params=params)).json()
    async with build_client(db, scope=PS, console_api_enabled=True) as ps_user:
        other = (await ps_user.get("/salesforce-id", params=params)).json()
    async with build_client(db, scope=SUPER_SCOPE, console_api_enabled=True) as admin:
        everything = (await admin.get("/salesforce-id", params=params)).json()
    assert everything["kind"] == "customer" and everything["name"]
    assert mine["kind"] == "customer" and mine["name"] == everything["name"]
    # taken, so a duplicate is still seen, but whose it is stays hidden
    assert other == {
        "id": params["id"],
        "kind": "account",  # taken: nothing about what holds it
        "name": None,
        "opportunity_id": None,
        "onboardings": 0,
    }
