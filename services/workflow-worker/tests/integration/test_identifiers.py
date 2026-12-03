"""Tenant identifiers, and the whole HIN flow through the controller.

``record_identifier`` keeps a number of the customer (a HIN) for its tenant. The flow tests drive an
onboarding through S02 and S09 with the events that would arrive: HIBCC's lookup answer (found or
not), and HIBCC's "HIN issued".

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.identifiers import TenantIdRepository
from app.repository.view import ViewRepository
from tests.integration.test_evaluation import begin, evaluate, outbox, rows, step_status
from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    client,
    db,
    event,
    one,
    post,
    published,
    started,
)

ISSUED = "hibcc.hin.issued"


def numbers(identifiers: Any) -> dict[str, Any]:
    """The state's identifiers without the customer's own Salesforce Account id."""
    return {k: v for k, v in dict(identifiers).items() if k != "salesforce_account"}


ANSWERED = "adapters.lookup.responded"


async def tenant_ids(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return await rows(
        db,
        "SELECT t.id_type, t.id_value, t.source, t.onboarding_case_uid::text, "
        "t.tenant_uid = c.tenant_uid, t.status FROM runtime.tenant_id t "
        f"JOIN runtime.onboarding_case c ON c.tenant_uid = t.tenant_uid WHERE c.uid = '{case}' "
        "AND t.id_type <> 'salesforce_account' ORDER BY t.id_value",
    )


def issued(case: str, hin: str = "HIN-1001", **extra: Any) -> dict[str, Any]:
    return event(ISSUED, {"onboarding_id": case}, identifiers={"hin": hin}, **extra)


# --------------------------------------------------------------------------- the action
async def test_an_event_that_carries_an_identifier_records_it_for_the_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-1")
    assert (await post(client, issued(case))).status_code == 202
    assert await tenant_ids(db, case) == [("hin", "HIN-1001", "hibcc", case, True, "verified")]


async def test_the_same_identifier_again_is_recorded_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-2")
    assert (await post(client, issued(case))).status_code == 202
    assert (await post(client, issued(case))).status_code == 202, "a new dedupe key"
    assert len(await tenant_ids(db, case)) == 1


async def test_a_tenant_may_have_more_than_one_hin(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-3")
    for hin in ("HIN-A", "HIN-B"):
        assert (await post(client, issued(case, hin))).status_code == 202
    assert [r[1] for r in await tenant_ids(db, case)] == ["HIN-A", "HIN-B"]


async def test_the_lookup_answer_can_carry_one_too(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-4")
    answer = event(
        ANSWERED,
        {"onboarding_id": case},
        status="found",
        values={"hibcc_result": {"found": True}},
        identifiers={"hin": "HIN-FOUND"},
    )
    assert (await post(client, answer)).status_code == 202
    found = await tenant_ids(db, case)
    assert [(r[0], r[1], r[2]) for r in found] == [("hin", "HIN-FOUND", "adapters")]


async def test_an_identifier_of_a_type_that_is_not_known_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-5")
    bad = event(ISSUED, {"onboarding_id": case}, identifiers={"duns": "123456789"})
    response = await post(client, bad)
    assert response.status_code == 422
    assert await tenant_ids(db, case) == []


async def test_an_identifier_must_have_a_value_of_a_sensible_size(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-6")
    for value in ("  ", "x" * 101):
        assert (await post(client, issued(case, value))).status_code == 422


async def test_an_event_type_with_no_record_identifier_action_does_not_record_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-7")
    other = event("okta.invitation.bounced", {"onboarding_id": case}, identifiers={"hin": "X"})
    assert (await post(client, other)).status_code == 202
    assert await tenant_ids(db, case) == [], "like values: only an event type that is set up for it"


async def test_a_hin_for_an_onboarding_that_is_not_known_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    unknown = event(
        ISSUED, {"external_ref": {"system": "hibcc", "id": "REQ-9"}}, identifiers={"hin": "H"}
    )
    assert (await post(client, unknown)).status_code == 409, "it needs the onboarding"


async def test_the_controller_reads_the_identifiers_of_the_tenant(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-8")
    assert (await post(client, issued(case, "HIN-READ"))).status_code == 202
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        loaded = await ViewRepository(session).state(uuid.UUID(case))
    assert numbers(loaded.state.identifiers) == {"hin": ("HIN-READ",)}


# ----------------------------------------------------------------- the whole flow, S02 to S09
def hibcc_answer(case: str, found: bool, hin: str = "HIN-FOUND") -> dict[str, Any]:
    return event(
        ANSWERED,
        {"onboarding_id": case},
        status="found" if found else "not_found",
        values={"hibcc_result": {"found": found}},
        **({"identifiers": {"hin": hin}} if found else {}),
    )


async def s09_actions(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return [o for o in await outbox(db, case) if o[0] == "S09"]


async def test_s09_waits_until_hibcc_has_answered(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-hin-10")
    await evaluate(db, case)
    assert "S09" not in await step_status(db, case), "HIBCC has not answered, so nobody knows"


async def test_when_hibcc_has_no_hin_s09_starts_and_asks_for_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-hin-11")
    await evaluate(db, case)
    assert (await post(client, hibcc_answer(case, found=False))).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S09"] == "started"
    queued = await s09_actions(db, case)
    assert ("S09", "call_adapter", "hibcc.request_hin", "pending") in queued
    assert {(o[1], o[3]) for o in queued} == {
        ("call_adapter", "pending"),
        ("create_task", "pending"),
        ("send_notice", "pending"),
    }
    payload = (
        await rows(
            db,
            "SELECT payload FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND payload->>'operation' = 'hibcc.request_hin'",
        )
    )[0][0]
    assert sorted(payload["inputs"]) == ["address", "legal_name"]


async def test_a_second_evaluation_does_not_ask_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-hin-12")
    await evaluate(db, case)
    assert (await post(client, hibcc_answer(case, found=False))).status_code == 202
    await evaluate(db, case)
    before = await s09_actions(db, case)
    unrelated = event("portal.users.changed", {"onboarding_id": case})
    assert (await post(client, unrelated)).status_code == 202
    await evaluate(db, case)
    assert await s09_actions(db, case) == before


async def test_s09_waits_for_the_hin_and_is_done_when_hibcc_issues_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-hin-13")
    await evaluate(db, case)
    assert (await post(client, hibcc_answer(case, found=False))).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S09"] == "started", "it waits for the HIN"
    assert (await post(client, issued(case, "HIN-ISSUED"))).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S09"] == "done"
    assert [r[1] for r in await tenant_ids(db, case) if r[0] == "hin"] == ["HIN-ISSUED"]
    facts = (
        await rows(
            db,
            f"SELECT facts FROM runtime.evaluation_log WHERE onboarding_case_uid = '{case}'",
        )
    )[-1][0]
    assert facts["hin_present"] is True and facts["hin_issued"] is True


async def test_when_hibcc_finds_a_hin_it_is_recorded_and_s09_never_starts(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-hin-14")
    await evaluate(db, case)
    assert (await post(client, hibcc_answer(case, found=True))).status_code == 202
    await evaluate(db, case)
    assert "S09" not in await step_status(db, case), "there is nothing to request"
    assert await s09_actions(db, case) == []
    assert [r[1] for r in await tenant_ids(db, case) if r[0] == "hin"] == ["HIN-FOUND"]
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.evaluation_log l, jsonb_each(l.facts) f "
            f"WHERE l.onboarding_case_uid = '{case}' AND f.key = 'hin_present' "
            "AND f.value = 'true'",
        )
        >= 1
    )


# --------------------------------------------------------------------------- the status
async def record(
    db: AsyncConnection,  # noqa: F811
    case: str,
    value: str,
    status: str,
) -> bool:
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        tenant = (
            await session.execute(
                text("SELECT tenant_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": uuid.UUID(case)},
            )
        ).scalar_one()
        recorded = await TenantIdRepository(session).record(
            tenant, uuid.UUID(case), "hin", value, "customer", status
        )
        await session.commit()
        return recorded


async def status_of(db: AsyncConnection, case: str, value: str) -> str:  # noqa: F811
    return str(
        await one(
            db,
            "SELECT t.status FROM runtime.tenant_id t JOIN runtime.onboarding_case c "
            f"ON c.tenant_uid = t.tenant_uid WHERE c.uid = '{case}' AND t.id_value = '{value}'",
        )
    )


async def test_a_number_the_customer_gave_is_unverified_until_someone_confirms_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-20")
    assert await record(db, case, "HIN-MINE", "unverified") is True
    assert await status_of(db, case, "HIN-MINE") == "unverified"
    assert await record(db, case, "HIN-MINE", "unverified") is False, "nothing changed"


async def test_hibcc_confirming_it_makes_it_verified_and_it_is_never_made_unverified_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-21")
    await record(db, case, "HIN-MINE", "unverified")
    assert (await post(client, issued(case, "HIN-MINE"))).status_code == 202, "HIBCC reports it"
    assert await status_of(db, case, "HIN-MINE") == "verified"
    assert len(await tenant_ids(db, case)) == 1, "the same row, upgraded"
    assert await record(db, case, "HIN-MINE", "unverified") is False
    assert await status_of(db, case, "HIN-MINE") == "verified", "not downgraded"


async def test_an_unverified_number_is_shown_but_the_controller_does_not_trust_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-22")
    await record(db, case, "HIN-UNSURE", "unverified")
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        loaded = await ViewRepository(session).state(uuid.UUID(case))
        everything = await TenantIdRepository(session).for_tenant(
            (await ViewRepository(session).workflow(uuid.UUID(case))).tenant_uid  # type: ignore[union-attr]
        )
    assert numbers(loaded.state.identifiers) == {}, "an unverified HIN is not a HIN yet"
    assert [(i.id_value, i.status) for i in everything if i.id_type == "hin"] == [
        ("HIN-UNSURE", "unverified")
    ]


async def test_a_record_identifier_row_without_a_status_records_it_unverified() -> None:
    from app.runtime.actions.records import RecordIdentifierParams

    assert RecordIdentifierParams().status.value == "unverified", "the careful default"
    assert RecordIdentifierParams.model_validate({"status": "verified"}).status.value == "verified"
    try:
        RecordIdentifierParams.model_validate({"status": "trusted"})
    except ValueError:
        return
    raise AssertionError("a status that is not in the list should be refused")


# ----------------------------------------------------------------------- the NPI, from E01
async def test_the_start_event_records_the_npi_of_the_organization_as_unverified(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    from tests.integration.test_event_api import start_event

    response = await post(client, start_event("006-npi-1", identifiers={"npi": "1234567893"}))
    assert response.status_code == 202, response.text
    case = str(response.json()["onboarding_case_uid"])
    assert await tenant_ids(db, case) == [
        ("npi", "1234567893", "salesforce", case, True, "unverified")
    ]


async def test_the_npi_is_optional_without_it_nothing_is_recorded(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-npi-2")
    assert await tenant_ids(db, case) == []


async def test_the_start_event_takes_no_other_identifier_than_an_npi(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    from tests.integration.test_event_api import start_event

    # E01 is set up to record an npi only: a hin sent with it is refused, nothing is kept
    response = await post(client, start_event("006-npi-3", identifiers={"hin": "HIN-1"}))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "identifier_not_allowed"


async def test_an_unverified_npi_is_not_trusted_but_the_npi_lookup_is_sent_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    from tests.integration.test_event_api import start_event

    response = await post(client, start_event("006-npi-4", identifiers={"npi": "1234567893"}))
    case = str(response.json()["onboarding_case_uid"])
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        loaded = await ViewRepository(session).state(uuid.UUID(case))
    assert numbers(loaded.state.identifiers) == {}, "unverified: not a fact"
    assert dict(loaded.state.unverified_identifiers) == {"npi": ("1234567893",)}
    from tests.integration.test_event_api import initialised

    await initialised(client, case)  # S02 starts once S01's records are valid
    await evaluate(db, case)
    npi_call = (
        await rows(
            db,
            "SELECT payload->'inputs' FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND payload->>'operation' = 'npi.lookup'",
        )
    )[0][0]
    assert npi_call == {"npi": "1234567893"}, "the lookup asks the registry about it"


async def test_the_registry_confirming_the_npi_makes_it_verified(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    from tests.integration.test_event_api import start_event

    response = await post(client, start_event("006-npi-5", identifiers={"npi": "1234567893"}))
    case = str(response.json()["onboarding_case_uid"])
    answer = event(
        ANSWERED,
        {"onboarding_id": case},
        status="found",
        values={"npi_result": {"found": True}},
        identifiers={"npi": "1234567893"},
    )
    assert (await post(client, answer)).status_code == 202
    assert [(r[0], r[1], r[5]) for r in await tenant_ids(db, case)] == [
        ("npi", "1234567893", "verified")
    ], "the same row, now verified"


# --------------------------------------------------------------------------- a HIN for a child site
async def add_account(
    db: AsyncConnection,  # noqa: F811
    case: str,
    key: str,
    parent: str | None = None,
) -> None:
    parent_sql = (
        f"(SELECT uid FROM runtime.onboarding_case_account WHERE onboarding_case_uid = '{case}' "
        f"AND account_key = '{parent}')"
        if parent
        else "NULL"
    )
    await db.exec_driver_sql(
        "INSERT INTO runtime.onboarding_case_account (created_by, updated_by, tenant_uid, "
        "onboarding_case_uid, account_key, name, parent_account_uid) "
        f"SELECT '{SYSTEM_UID}', '{SYSTEM_UID}', c.tenant_uid, c.uid, '{key}', '{key}', "
        f"{parent_sql} FROM runtime.onboarding_case c WHERE c.uid = '{case}'"
    )


SYSTEM_UID = "ffffffff-ffff-ffff-ffff-ffffffffffff"


async def loaded_state(db: AsyncConnection, case: str) -> Any:  # noqa: F811
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        return (await ViewRepository(session).state(uuid.UUID(case))).state


async def test_a_child_site_may_have_a_hin_of_its_own(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-30")
    await add_account(db, case, "site_1")
    response = await post(client, issued(case, "HIN-SITE-1", account="site_1"))
    assert response.status_code == 202, response.text
    found = await rows(
        db,
        "SELECT i.id_value, a.account_key FROM runtime.tenant_id i "
        "JOIN runtime.onboarding_case_account a ON a.uid = i.onboarding_case_account_uid "
        f"WHERE i.onboarding_case_uid = '{case}'",
    )
    assert found == [("HIN-SITE-1", "site_1")]


async def test_a_site_that_does_not_exist_is_refused_and_nothing_is_recorded(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-31")
    response = await post(client, issued(case, "HIN-NOBODY", account="site_9"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "account_not_found"
    assert await tenant_ids(db, case) == []


async def test_a_site_uses_its_own_hin_else_the_customers_and_its_own_is_not_the_customers(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-hin-32")
    await add_account(db, case, "parent")
    await add_account(db, case, "site_1", "parent")
    await add_account(db, case, "site_2", "parent")
    assert (await post(client, issued(case, "HIN-SITE-1", account="site_1"))).status_code == 202
    state = await loaded_state(db, case)
    assert state.identifiers.get("hin") is None, "a site's HIN is not the customer's"
    assert state.identifier_for("site_1", "hin") == ("HIN-SITE-1", "account")
    assert state.identifier_for("site_2", "hin") is None, "no HIN anywhere yet"
    assert (await post(client, issued(case, "HIN-CUSTOMER"))).status_code == 202
    state = await loaded_state(db, case)
    assert state.identifiers["hin"] == ("HIN-CUSTOMER",)
    assert state.identifier_for("site_1", "hin") == ("HIN-SITE-1", "account")
    assert state.identifier_for("site_2", "hin") == ("HIN-CUSTOMER", "customer")
