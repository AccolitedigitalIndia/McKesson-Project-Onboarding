"""``GET /staff``: a caller who sees every tenant names the tenant for a customer role."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncConnection

from itests.test_event_api import SUPER_SCOPE, build_client  # noqa: F401  (fixtures)

PS = "00000000-0000-0000-0000-000000020000"
SES = "00000000-0000-0000-0000-000000030000"


async def test_a_super_tenant_caller_listing_a_customer_role_is_told_to_name_the_tenant(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope=SUPER_SCOPE) as admin:
        response = await admin.get("/staff", params={"role": "primary"})
    assert response.status_code == 422, response.text  # not a 503 that looks like an outage
    assert response.json()["error"]["code"] == "tenant_required_for_external_role"


async def test_naming_the_tenant_lists_that_tenants_contacts(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope=SUPER_SCOPE) as admin:
        response = await admin.get("/staff", params={"role": "primary", "tenant_uid": PS})
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)


async def test_a_tenant_the_caller_cannot_see_looks_empty(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope=SES) as ses_user:
        response = await ses_user.get(
            "/staff", params={"role": "onboarding.specialist", "tenant_uid": PS}
        )
    assert response.status_code == 200 and response.json() == []


async def test_an_unknown_tenant_uid_must_be_a_uuid(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, scope=SUPER_SCOPE) as admin:
        response = await admin.get("/staff", params={"role": "primary", "tenant_uid": "nope"})
    assert response.status_code == 422
