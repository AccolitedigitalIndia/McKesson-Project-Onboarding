"""GET /validation/{customer_id} — engine output overlaid on stored history.

The customer store seeds from `customers.json` (historical broker / regulator
records) and `/validation` upserts B1.5 engine output by `type` on each call.
The engine is a deterministic format/presence checker, not a verifier — it
only writes a record when it has a complaint (missing field, bad format,
data-quality warning). Clean customers come back with their fixture
verifications untouched.
"""

from __future__ import annotations

from app.main import app
from fastapi.testclient import TestClient

# customers_store is reset between tests by the autouse fixture in
# tests/conftest.py; mutation through the `patch_business_info` fixture.


def test_clean_customer_validation_preserves_fixture_history(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Patel's fixture data passes all engine rules for independent_pharmacy
    # (npi/dea/state_license_number all populated and well-formed). The
    # engine has no exceptions, so /validation must not overwrite the
    # broker-attributed fixture records.
    with TestClient(app) as client:
        r = client.get("/validation/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert "records" in body and "confidenceScore" in body
    records = body["records"]
    assert isinstance(records, list) and len(records) > 0
    hin_records = [v for v in records if v["type"] == "hin"]
    assert len(hin_records) == 1
    assert hin_records[0]["status"] == "warning"
    # HIN warning → confidence capped at 0.7
    assert body["confidenceScore"] == 0.7
    by_type = {v["type"]: v for v in records}
    assert by_type["state_license"]["source"] == "lexisnexis"
    assert by_type["dea"]["source"] == "dea_broker"


def test_validation_emits_engine_record_for_missing_required_field(
    mock_jwt_headers: dict[str, str],
    patch_business_info,
) -> None:
    # Plant a broken customer in the store: clear Patel's DEA. Engine
    # must surface a missing_required_field exception, /validation must
    # upsert a workflow_engine-sourced record overwriting the prior
    # dea_broker entry.
    patch_business_info("cust-patel-ophthalmology", dea=None)
    with TestClient(app) as client:
        r = client.get("/validation/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    by_type = {v["type"]: v for v in r.json()["records"]}
    assert by_type["dea"]["source"] == "workflow_engine"
    assert by_type["dea"]["status"] == "failed"
    assert by_type["dea"]["identifier"] is None
    # The unrelated state_license entry stays as broker-attributed.
    assert by_type["state_license"]["source"] == "lexisnexis"


def test_validation_emits_engine_record_for_invalid_format(
    mock_jwt_headers: dict[str, str],
    patch_business_info,
) -> None:
    patch_business_info("cust-patel-ophthalmology", npi="not-a-number")
    with TestClient(app) as client:
        r = client.get("/validation/cust-patel-ophthalmology", headers=mock_jwt_headers)
    by_type = {v["type"]: v for v in r.json()["records"]}
    # Patel's fixture had no NPI verification, so the engine record is
    # appended (not overwriting). Identifier echoed back so the user
    # can see what they entered.
    assert by_type["npi"]["source"] == "workflow_engine"
    assert by_type["npi"]["status"] == "failed"
    assert by_type["npi"]["identifier"] == "not-a-number"


def test_validation_preserves_non_engine_verification_types(
    mock_jwt_headers: dict[str, str],
) -> None:
    # NovaMed has a `credit` verification from experian_business — the
    # engine doesn't speak credit at all, so the fixture entry survives
    # the overlay regardless of whether the engine wrote anything else.
    with TestClient(app) as client:
        r = client.get("/validation/cust-novamed-gpo", headers=mock_jwt_headers)
    assert r.status_code == 200
    credit = [v for v in r.json()["records"] if v["type"] == "credit"]
    assert len(credit) == 1
    assert credit[0]["source"] == "experian_business"


def test_validation_returns_404_for_unknown_customer(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        r = client.get("/validation/nope", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_validation_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/validation/cust-patel-ophthalmology")
    assert r.status_code == 401


def test_validation_rejects_oversized_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    oversized = "x" * 65
    with TestClient(app) as client:
        r = client.get(f"/validation/{oversized}", headers=mock_jwt_headers)
    assert r.status_code == 422
