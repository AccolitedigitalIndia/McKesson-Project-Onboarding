"""The start event may name the tenant code; otherwise it comes from the opportunity id.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.schemas import TenantIn
from app.tenant_code import tenant_code_for
from itests.helpers import committed_change
from itests.test_evaluation import rows
from itests.test_event_api import (  # noqa: F401  (fixtures)
    SYSTEM_USER,
    build_client,
    one,
    post,
    start_event,
)


def named(opportunity: str, code: str | None, name: str = "Patel Ophthalmology") -> dict[str, Any]:
    tenant: dict[str, Any] = {"name": name, "salesforce_account_id": f"001-{opportunity}"}
    if code is not None:
        tenant["code"] = code
    return start_event(opportunity, tenant=tenant)


async def code_of(db: AsyncConnection, case: str) -> str:  # noqa: F811
    return str(
        await one(
            db,
            "SELECT t.tenant_code FROM onboard.tenant t JOIN runtime.onboarding_case c "
            f"ON c.tenant_uid = t.uid WHERE c.uid = '{case}'",
        )
    )


async def test_a_code_the_event_names_is_the_code_of_the_new_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    response = await post(client, named("006-code-1", "ACME_ODD_1"))
    assert response.status_code == 202, response.text
    assert response.json()["started"] is True
    assert await code_of(db, response.json()["onboarding_case_uid"]) == "ACME_ODD_1"


async def test_without_a_code_it_comes_from_the_opportunity_id_as_before(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    response = await post(client, named("006-code-2", None))
    assert await code_of(db, response.json()["onboarding_case_uid"]) == tenant_code_for(
        "006-code-2"
    )


async def test_the_same_opportunity_sent_again_with_the_same_code_makes_no_second_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first = await post(client, named("006-code-3", "ACME_ODD_3"))
    again = await post(client, named("006-code-3", "ACME_ODD_3"))  # a new dedupe key
    assert again.status_code == 202
    assert again.json()["started"] is False and again.json()["status"] == "ignored"
    assert first.json()["onboarding_case_uid"] is not None
    assert (
        await one(db, "SELECT count(*) FROM onboard.tenant WHERE tenant_code = 'ACME_ODD_3'") == 1
    )


async def test_a_code_that_belongs_to_another_onboarding_is_refused_and_nothing_is_kept(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    assert (await post(client, named("006-code-4", "ACME_SHARED"))).status_code == 202
    clash = await post(client, named("006-code-5", "ACME_SHARED"))
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "tenant_code_taken"
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-code-5'"
        )
        == 0
    ), "the second onboarding was not started"
    assert (
        await one(db, "SELECT count(*) FROM onboard.tenant WHERE tenant_code = 'ACME_SHARED'") == 1
    )


async def test_a_code_of_a_tenant_that_holds_another_customers_account_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    published: AsyncEngine,
) -> None:
    async with committed_change(  # user-service reads the database on its own connection
        published,
        "WITH t AS (INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, "
        f"updated_by) VALUES ('OTHER_CUSTOMER', 'external', 'Someone else', '{SYSTEM_USER}', "
        f"'{SYSTEM_USER}') RETURNING uid) INSERT INTO runtime.tenant_id (created_by, updated_by, "
        "tenant_uid, id_type, id_value, source, status) SELECT "
        f"'{SYSTEM_USER}', '{SYSTEM_USER}', uid, 'salesforce_account', '001-SOMEONE-ELSE', "
        "'salesforce', 'verified' FROM t",
        "WITH gone AS (DELETE FROM runtime.tenant_id WHERE id_value = '001-SOMEONE-ELSE') "
        "DELETE FROM onboard.tenant WHERE tenant_code = 'OTHER_CUSTOMER'",
    ):
        response = await post(client, named("006-code-6", "OTHER_CUSTOMER"))
        await db.rollback()  # its open transaction would hold rows against the undo
    assert response.status_code == 409, "it would have adopted another customer's tenant"
    assert response.json()["error"]["code"] == "tenant_code_taken"


async def test_a_code_of_a_tenant_with_no_account_yet_is_taken_by_the_customer(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    published: AsyncEngine,
) -> None:
    """The invitation service makes a tenant by its code before the customer's start event: that
    tenant (no Salesforce account yet) is the customer's, and the event gives it its account."""
    async with committed_change(
        published,
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, updated_by) "
        f"VALUES ('INVITED_FIRST', 'external', 'Invited', '{SYSTEM_USER}', '{SYSTEM_USER}')",
        "SELECT 1",  # the cases made on it go with the test's own cleanup
    ):
        response = await post(client, named("006-code-6b", "INVITED_FIRST"))
    assert response.status_code == 202, response.text
    assert (
        await one(db, "SELECT count(*) FROM onboard.tenant WHERE tenant_code = 'INVITED_FIRST'")
        == 1
    )


async def test_a_code_that_belongs_to_an_internal_tenant_is_refused_not_a_500(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    internal = (
        await rows(
            db, "SELECT tenant_code FROM onboard.tenant WHERE tenant_type = 'internal' LIMIT 1"
        )
    )[0][0]
    response = await post(client, named("006-code-7", internal))
    assert response.status_code == 409 and response.json()["error"]["code"] == "tenant_code_taken"


def test_the_tenant_part_of_the_envelope_takes_an_optional_code() -> None:
    assert TenantIn(name="x").code is None
    assert TenantIn(name="x", code="ACME_1").code == "ACME_1"
    assert TenantIn(name="x", code="acme-1 any text").code == "acme-1 any text", "no format check"


async def test_the_start_panel_preview_uses_the_code_it_is_given(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, console_api_enabled=True) as screen:
        derived = (await screen.get("/tenant-code", params={"opportunity_id": "006-7003"})).json()
        mine = (
            await screen.get(
                "/tenant-code",
                params={"opportunity_id": "006-7003", "code": "ACME_EVEN_2"},
            )
        ).json()
        odd = (
            await screen.get(
                "/tenant-code",
                params={"opportunity_id": "006-7008", "code": "ACME_ODD_7"},
            )
        ).json()
    assert derived["tenant_code"] == "OPP_006_7003_0AF25DF3"
    assert mine["tenant_code"] == "ACME_EVEN_2" and mine["simulated_hibcc_finds_a_hin"] is False
    assert odd["tenant_code"] == "ACME_ODD_7" and odd["simulated_hibcc_finds_a_hin"] is True


async def test_a_code_the_database_does_not_accept_is_a_clear_422_and_keeps_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    for bad in ("acme-1", "lower_case", "9STARTS_WITH_DIGIT", "A" * 26):
        response = await post(client, named("006-code-9", bad))
        assert response.status_code == 422, bad
        error = response.json()["error"]
        assert error["code"] == "tenant_code_rejected"
        assert "capital letters" in error["message"] and bad not in error["message"]
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-code-9'"
        )
        == 0
    ), "nothing was kept"


async def test_a_tenant_an_earlier_try_of_the_same_event_left_behind_is_reused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The user-service commits the tenant at once; if the runner's transaction then rolled back,
    the tenant is there with no case and no Salesforce id. The same event must find it."""
    code = tenant_code_for("006-orphan-2")
    await db.exec_driver_sql(
        "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, updated_by) "
        f"VALUES ('{code}', 'external', 'Patel Ophthalmology', '{SYSTEM_USER}', '{SYSTEM_USER}')"
    )
    response = await post(client, named("006-orphan-2", None))
    assert response.status_code == 202, response.text
    assert response.json()["started"] is True
    assert await one(db, f"SELECT count(*) FROM onboard.tenant WHERE tenant_code = '{code}'") == 1


async def test_a_tenant_that_has_another_opportunitys_case_is_still_refused_after_the_orphan_rule(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first = await post(client, named("006-orphan-3", "ACME_ORPHAN_3"))
    assert first.status_code == 202
    clash = await post(client, named("006-orphan-4", "ACME_ORPHAN_3"))
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "tenant_code_taken"
