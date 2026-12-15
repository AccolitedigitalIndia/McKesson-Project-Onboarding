"""The primary user of a tenant (MPL-1061, AC1): one per tenant, restart-safe, validated."""
# ruff: noqa: E501

from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from app.adapters.onboarding import InProcessOnboardService
from itests.helpers import (
    EMAIL,
    event,
    post,
    post_and_settle,
    sessions,
    settle,
    start_and_settle,
    start_event,
)
from itests.test_evaluation import rows
from itests.test_event_api import one

PRIMARIES = (
    "SELECT count(*) FROM onboard.user_tenant ut JOIN onboard.user_addon_info a "
    "ON a.user_uid = ut.user_uid WHERE ut.tenant_uid = '{t}' AND a.is_primary"
)


async def test_ac1_one_case_and_one_primary_user(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-pu-1")
    case, tenant = body["onboarding_case_uid"], body["tenant_uid"]
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-pu-1'"
        )
        == 1
    )
    assert await one(db, PRIMARIES.format(t=tenant)) == 1
    linked = await one(
        db,
        "SELECT lower(u.email) FROM runtime.onboarding_case c "
        f"JOIN onboard.\"user\" u ON u.uid = c.primary_user_uid WHERE c.uid = '{case}'",
    )
    assert linked == EMAIL


async def test_restart_after_corrected_email_leaves_one_user(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-pu-2")
    case, tenant = body["onboarding_case_uid"], body["tenant_uid"]
    # Sales corrects the contact's email on the start request, then S01 is restarted
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET payload = jsonb_set(payload, '{contact,email}', "
        "'\"corrected@example.invalid\"') "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'salesforce.opportunity.secure_voc'"
    )
    assert (
        await post(client, event("onboard.setup.restarted", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    users = await rows(
        db,
        'SELECT lower(u.email), a.okta_login FROM onboard.user_tenant ut JOIN onboard."user" u '
        "ON u.uid = ut.user_uid JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
        f"WHERE ut.tenant_uid = '{tenant}'",
    )
    assert users == [("corrected@example.invalid", "corrected@example.invalid")]
    assert await one(db, PRIMARIES.format(t=tenant)) == 1


async def test_a_restart_after_the_user_was_invited_fails_for_staff(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-pu-3")
    case, tenant = body["onboarding_case_uid"], body["tenant_uid"]
    await db.exec_driver_sql(
        "UPDATE onboard.user_addon_info SET okta_user_id = '00uINVITED' WHERE user_uid IN "
        f"(SELECT user_uid FROM onboard.user_tenant WHERE tenant_uid = '{tenant}')"
    )
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET payload = jsonb_set(payload, '{contact,email}', "
        "'\"other@example.invalid\"') "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'salesforce.opportunity.secure_voc'"
    )
    await post(client, event("onboard.setup.restarted", {"onboarding_id": case}))
    await settle(db, case)
    titles = await rows(
        db,
        f"SELECT title FROM runtime.task WHERE onboarding_case_uid = '{case}' AND status = 'open'",
    )
    assert ("Onboarding setup failed: onboard.create_user",) in titles
    assert (
        await one(db, f"SELECT count(*) FROM onboard.\"user_tenant\" WHERE tenant_uid = '{tenant}'")
        == 1
    )


async def test_a_second_opportunity_of_the_same_account_keeps_the_first_primary(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = await post_and_settle(client, db, start_event("006-pu-4"))
    again = start_event("006-pu-5")
    again["tenant"] = start_event("006-pu-4")["tenant"]  # the same Salesforce Account
    again["contact"] = {"email": "second.contact@example.invalid", "first_name": "Sam"}
    second = await post_and_settle(client, db, again)
    assert second["tenant_uid"] == first["tenant_uid"]
    assert await one(db, PRIMARIES.format(t=first["tenant_uid"])) == 1
    members = await one(
        db, f"SELECT count(*) FROM onboard.user_tenant WHERE tenant_uid = '{first['tenant_uid']}'"
    )
    assert members == 2


async def test_validate_records_requires_exactly_one_primary(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-pu-6")
    case, tenant = body["onboarding_case_uid"], body["tenant_uid"]
    ctx = SimpleNamespace(
        onboarding_case_uid=uuid.UUID(case), tenant_uid=uuid.UUID(tenant), session=None
    )

    async def problems() -> list[str]:
        async with sessions(db)() as session:
            ctx.session = session
            found = await InProcessOnboardService().validate_records(ctx, [], [])  # type: ignore[arg-type]
            return [p for p in found if p.startswith("primary_user")]

    assert await problems() == []
    await db.exec_driver_sql(
        "UPDATE onboard.user_addon_info SET is_primary = false WHERE user_uid IN "
        f"(SELECT user_uid FROM onboard.user_tenant WHERE tenant_uid = '{tenant}')"
    )
    assert await problems() == ["primary_user_conflict"], "no primary"
    await db.exec_driver_sql(
        "UPDATE onboard.user_addon_info SET is_primary = true WHERE user_uid IN "
        f"(SELECT user_uid FROM onboard.user_tenant WHERE tenant_uid = '{tenant}')"
    )
    other = await db.exec_driver_sql(
        'INSERT INTO onboard."user" (user_type, email, display_name, status, created_by, updated_by) '
        "VALUES ('external', 'second-primary@example.invalid', 'S', 'pending_approval', "
        "'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff') RETURNING uid"
    )
    uid = other.scalar_one()
    await db.exec_driver_sql(
        "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, is_primary, created_by, updated_by) "
        f"VALUES ('{uid}', 'external', 'second-primary@example.invalid', true, "
        "'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff')"
    )
    await db.exec_driver_sql(
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
        f"VALUES ('{uid}', '{tenant}', 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff')"
    )
    assert await problems() == ["primary_user_conflict"], "two primaries"


async def dead_create_user(db: AsyncConnection, case: str) -> int:
    return await one(
        db,
        "SELECT count(*) FROM runtime.outbox_action o JOIN config.adapter_operation op "
        f"ON op.uid = o.adapter_operation_uid WHERE o.onboarding_case_uid = '{case}' "
        "AND op.operation_key = 'create_user' AND o.status = 'dead_letter'",
    )


async def test_a_returning_primary_of_another_customer_is_not_a_second_primary_here(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    # Y is the primary of customer C
    other = start_event("006-pu-7")
    other["contact"] = {"email": "returning.y@example.invalid", "first_name": "Y"}
    await post_and_settle(client, db, other)
    # customer B has its own primary
    first = await post_and_settle(client, db, start_event("006-pu-8"))
    # a second opportunity of B names Y as its contact
    again = start_event("006-pu-9")
    again["tenant"] = start_event("006-pu-8")["tenant"]
    again["contact"] = {"email": "returning.y@example.invalid", "first_name": "Y"}
    second = await post_and_settle(client, db, again)
    assert second["tenant_uid"] == first["tenant_uid"]
    assert await dead_create_user(db, second["onboarding_case_uid"]) == 1
    assert await one(db, PRIMARIES.format(t=first["tenant_uid"])) == 1


async def test_a_user_of_two_customers_is_not_renamed_by_a_restart_of_one(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    a = start_event("006-pu-10")
    a["contact"] = {"email": "shared.x@example.invalid", "first_name": "X"}
    await post_and_settle(client, db, a)
    b = start_event("006-pu-11")
    b["contact"] = {"email": "shared.x@example.invalid", "first_name": "X"}
    b["tenant"] = {"name": "Other Clinic", "salesforce_account_id": "001-OTHER-PU"}
    second = await post_and_settle(client, db, b)
    case = second["onboarding_case_uid"]
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET payload = jsonb_set(payload, '{contact,email}', "
        "'\"renamed@example.invalid\"') "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'salesforce.opportunity.secure_voc'"
    )
    await post(client, event("onboard.setup.restarted", {"onboarding_id": case}))
    await settle(db, case)
    assert await dead_create_user(db, case) == 1
    kept = await one(
        db, "SELECT count(*) FROM onboard.\"user\" WHERE lower(email) = 'shared.x@example.invalid'"
    )
    assert kept == 1, "the user of the first customer keeps their email"
