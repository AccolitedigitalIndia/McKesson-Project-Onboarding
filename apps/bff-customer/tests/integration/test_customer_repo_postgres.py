"""PostgresCustomerRepository against a real database.

Skipped unless TEST_DATABASE_URL is set. It DROPS AND RECREATES the app tables
in that database — point it at a throwaway database, never a real one:

    createdb mckesson_test
    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test pytest -k postgres
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from app.data import customer_repo
from app.data.fixtures import load_customers, load_insights
from app.db import models
from app.db.engine import dispose_engine, get_engine, get_sessionmaker
from shared_api.schemas import (
    RegulatoryVerificationRecord,
    VerificationStatusEnum,
    VerificationTypeEnum,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

PATEL = "cust-patel-ophthalmology"


@pytest_asyncio.fixture
async def pg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    await dispose_engine()
    async with get_engine().begin() as conn:
        await conn.run_sync(models.metadata.drop_all)
        await conn.run_sync(models.metadata.create_all)
    async with get_sessionmaker()() as session, session.begin():
        await customer_repo.seed_customers(session, load_customers())
        await customer_repo.seed_insights(session, load_customers(), load_insights())
    yield
    async with get_engine().begin() as conn:
        await conn.run_sync(models.metadata.drop_all)
    await dispose_engine()


async def test_seed_round_trips_every_fixture_customer(pg: None) -> None:
    for expected in load_customers():
        actual = await customer_repo.get(expected.id)
        assert actual is not None
        assert actual.model_dump(by_alias=True) == expected.model_dump(by_alias=True)
    assert len(await customer_repo.list_all()) == len(load_customers())
    assert await customer_repo.get("nope") is None


async def test_seed_is_idempotent(pg: None) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await customer_repo.seed_customers(session, load_customers())
    patel = await customer_repo.get(PATEL)
    assert patel is not None
    expected = next(c for c in load_customers() if c.id == PATEL)
    assert len(patel.verifications) == len(expected.verifications)
    assert len(patel.contacts) == len(expected.contacts)


def _record(vtype: VerificationTypeEnum, vid: str, status: VerificationStatusEnum):
    return RegulatoryVerificationRecord(id=vid, type=vtype, status=status, identifier="x")


async def test_upsert_overwrites_same_type_and_appends_new(pg: None) -> None:
    before = await customer_repo.get(PATEL)
    assert before is not None
    n = len(before.verifications)
    merged = await customer_repo.upsert_verifications(
        PATEL,
        [
            _record(VerificationTypeEnum.hin, "verif-engine-hin", VerificationStatusEnum.passed),
            _record(VerificationTypeEnum.npi, "verif-engine-npi", VerificationStatusEnum.passed),
        ],
    )
    by_type = {v.type: v for v in merged}
    assert by_type[VerificationTypeEnum.hin].id == "verif-engine-hin"
    assert by_type[VerificationTypeEnum.hin].status == VerificationStatusEnum.passed
    # hin existed -> replaced in place; npi is new unless the fixture had it.
    had_npi = any(v.type == VerificationTypeEnum.npi for v in before.verifications)
    assert len(merged) == n + (0 if had_npi else 1)


async def test_upsert_unknown_customer_raises(pg: None) -> None:
    with pytest.raises(KeyError):
        await customer_repo.upsert_verifications("nope", [])


async def test_reset_restores_fixture_state(pg: None) -> None:
    await customer_repo.upsert_verifications(
        PATEL, [_record(VerificationTypeEnum.hin, "verif-x", VerificationStatusEnum.failed)]
    )
    await customer_repo.reset()
    patel = await customer_repo.get(PATEL)
    expected = next(c for c in load_customers() if c.id == PATEL)
    assert patel is not None
    assert patel.model_dump(by_alias=True) == expected.model_dump(by_alias=True)


async def test_invite_claim_binds_sub_once(pg: None) -> None:
    await customer_repo.add_invite("Dr.Patel@Clinic.test", PATEL, "owner")
    await customer_repo.add_invite("dr.patel@clinic.test", PATEL, "owner")  # idempotent

    assert await customer_repo.get_link_for_sub("00u-1") is None
    link = await customer_repo.claim_invite("00u-1", "dr.patel@CLINIC.test")
    assert link is not None
    assert (link.customer_code, link.role) == (PATEL, "owner")
    assert link.customer_name == "Patel Retina Specialists, LLC"

    # Bound to the sub: resolves without the email, and the invite is spent.
    assert await customer_repo.get_link_for_sub("00u-1") == link
    assert await customer_repo.claim_invite("00u-2", "dr.patel@clinic.test") is None


async def test_concurrent_first_logins_only_one_wins(pg: None) -> None:
    await customer_repo.add_invite("shared@clinic.test", PATEL)
    results = await asyncio.gather(
        customer_repo.claim_invite("00u-a", "shared@clinic.test"),
        customer_repo.claim_invite("00u-b", "shared@clinic.test"),
    )
    assert sum(r is not None for r in results) == 1


async def test_insights_round_trip_and_exists(pg: None) -> None:
    expected = [i for i in load_insights() if i.customer_id == PATEL]
    assert expected, "fixture should have an insight for the hero customer"
    got = await customer_repo.get_insights(PATEL)
    assert [i.model_dump(by_alias=True) for i in got] == [
        i.model_dump(by_alias=True) for i in expected
    ]
    assert await customer_repo.exists(PATEL) is True
    assert await customer_repo.exists("nope") is False


async def test_seed_insights_is_idempotent(pg: None) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await customer_repo.seed_insights(session, load_customers(), load_insights())
    expected = [i for i in load_insights() if i.customer_id == PATEL]
    assert len(await customer_repo.get_insights(PATEL)) == len(expected)
