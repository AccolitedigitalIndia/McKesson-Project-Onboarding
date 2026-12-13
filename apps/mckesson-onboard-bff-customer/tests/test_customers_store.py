"""In-memory customer store: seed from fixtures, overlay verification updates."""

from __future__ import annotations

import pytest
from app.data import customers_store
from shared_api.schemas import (
    RegulatoryVerificationRecord,
    VerificationStatusEnum,
    VerificationTypeEnum,
)

# customers_store is reset between tests by the autouse fixture in
# tests/conftest.py — no per-file reset needed.


def test_get_returns_none_for_unknown_customer() -> None:
    assert customers_store.get("nope") is None


def test_get_seeds_from_fixtures_on_first_access() -> None:
    patel = customers_store.get("cust-patel-ophthalmology")
    assert patel is not None
    assert patel.business_info.dba == "Patel Ophthalmology"
    # Fixture verifications come through verbatim before any runtime
    # mutation — the store is a faithful seed of customers.json.
    types = {v.type for v in patel.verifications}
    assert VerificationTypeEnum.hin in types


def test_list_all_returns_one_record_per_archetype() -> None:
    from shared_api.schemas import ArchetypeEnum

    customers = customers_store.list_all()
    assert len(customers) == 5
    assert {c.archetype for c in customers} == set(ArchetypeEnum)


def test_get_returns_deep_copy_so_mutations_do_not_leak() -> None:
    first = customers_store.get("cust-patel-ophthalmology")
    assert first is not None
    first.verifications.clear()
    second = customers_store.get("cust-patel-ophthalmology")
    assert second is not None
    assert len(second.verifications) > 0


def test_upsert_replaces_existing_record_by_type() -> None:
    # Patel has a fixture HIN with status=warning. Upsert a fresh HIN
    # record and confirm there's still exactly one HIN entry, with the
    # new value.
    new_hin = RegulatoryVerificationRecord(
        id="verif-cust-patel-ophthalmology-hin",
        type=VerificationTypeEnum.hin,
        identifier="123456789",
        status=VerificationStatusEnum.passed,
        source="workflow_engine",
        issues=[],
        checked_at=None,
        details=None,
    )
    merged = customers_store.upsert_verifications("cust-patel-ophthalmology", [new_hin])
    hin_records = [v for v in merged if v.type == VerificationTypeEnum.hin]
    assert len(hin_records) == 1
    assert hin_records[0].source == "workflow_engine"
    assert hin_records[0].status == VerificationStatusEnum.passed


def test_upsert_appends_new_type_without_disturbing_existing() -> None:
    # Patel's fixture has no NPI verification. Upsert one and confirm
    # both the original entries and the new NPI come back.
    new_npi = RegulatoryVerificationRecord(
        id="verif-cust-patel-ophthalmology-npi",
        type=VerificationTypeEnum.npi,
        identifier="1234567893",
        status=VerificationStatusEnum.passed,
        source="workflow_engine",
        issues=[],
    )
    merged = customers_store.upsert_verifications("cust-patel-ophthalmology", [new_npi])
    types = [v.type for v in merged]
    # New type appended; existing HIN survives.
    assert VerificationTypeEnum.npi in types
    assert VerificationTypeEnum.hin in types


def test_upsert_raises_for_unknown_customer() -> None:
    record = RegulatoryVerificationRecord(
        id="verif-x",
        type=VerificationTypeEnum.npi,
        identifier="1",
        status=VerificationStatusEnum.passed,
    )
    with pytest.raises(KeyError):
        customers_store.upsert_verifications("nope", [record])


def test_reset_clears_store_and_re_seeds_on_next_access() -> None:
    # Mutate, reset, then read again — the read must show fixture state,
    # not the prior mutation. Pins the test-isolation contract.
    new_hin = RegulatoryVerificationRecord(
        id="verif-cust-patel-ophthalmology-hin",
        type=VerificationTypeEnum.hin,
        identifier="999",
        status=VerificationStatusEnum.passed,
        source="workflow_engine",
        issues=[],
    )
    customers_store.upsert_verifications("cust-patel-ophthalmology", [new_hin])
    customers_store.reset()
    fresh = customers_store.get("cust-patel-ophthalmology")
    assert fresh is not None
    hin_records = [v for v in fresh.verifications if v.type == VerificationTypeEnum.hin]
    assert hin_records[0].source == "hibicc"  # back to fixture value
