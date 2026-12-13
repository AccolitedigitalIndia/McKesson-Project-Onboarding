"""B1.4 broker simulation: DEA / accreditation / credit lookups.

Sentinels force specific states; fixture identifiers return canonical
canned responses; everything else returns a generic positive response.
"""

from __future__ import annotations

import pytest
from app.main import app
from fastapi.testclient import TestClient
from structlog.testing import capture_logs


def test_dea_sentinel_expired(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/dea/XP9999999", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["licenseNumber"] == "XP9999999"
    assert body["status"] == "expired"
    assert body["expiresOn"] == "2024-12-31"


def test_dea_sentinel_not_found(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/dea/NF9999999", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "not_found"
    assert body["registrantName"] is None


def test_dea_sentinel_invalid(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/dea/IN9999999", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "invalid"


def test_dea_canonical_for_fixture_customer(mock_jwt_headers: dict[str, str]) -> None:
    # Patel's DEA from customers.json — broker should echo the legal_name.
    with TestClient(app) as client:
        r = client.get("/brokers/dea/DE9876543", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "valid"
    assert body["registrantName"] == "Patel Retina Specialists, LLC"


def test_dea_generic_fallback(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/dea/AB1234567", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "valid"
    assert body["registrantName"] == "Generic Demo Registrant"


def test_dea_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/dea/AB1234567")
    assert r.status_code == 401


def test_accreditation_sentinel_expired(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/9999999990", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "expired"
    # accreditingBody is None for every sentinel state — guard against a
    # regression that wrongly populates it when status != active.
    assert body["accreditingBody"] is None


def test_accreditation_sentinel_not_found(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/9999999991", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "not_found"


def test_accreditation_sentinel_inactive(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/9999999992", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "inactive"


def test_accreditation_canonical_for_fixture_customer(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Patel's NPI from customers.json.
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/1234567893", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "active"
    assert body["accreditingBody"] == "URAC"


def test_accreditation_generic_fallback(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/0000000001", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "active"
    assert body["accreditingBody"] == "URAC"


def test_accreditation_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/accreditation/1234567893")
    assert r.status_code == 401


def test_accreditation_path_max_length_enforced(mock_jwt_headers: dict[str, str]) -> None:
    overlong = "9" * 33  # max_length=32
    with TestClient(app) as client:
        r = client.get(f"/brokers/accreditation/{overlong}", headers=mock_jwt_headers)
    assert r.status_code == 422


def test_credit_sentinel_poor(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/credit/99-9999990", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "poor"
    assert body["scoreBand"] == "C"


def test_credit_sentinel_not_found(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/credit/99-9999991", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "not_found"
    # not_found has no score — guard against a regression that wrongly
    # populates scoreBand when the bureau couldn't resolve the entity.
    assert body["scoreBand"] is None


def test_credit_sentinel_watch(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/credit/99-9999992", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "watch"
    assert body["scoreBand"] == "B"


def test_credit_canonical_for_fixture_customer(mock_jwt_headers: dict[str, str]) -> None:
    # Patel's tax_id from customers.json.
    with TestClient(app) as client:
        r = client.get("/brokers/credit/12-3456789", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "good"
    assert body["scoreBand"] == "A"


def test_credit_generic_fallback(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/credit/00-0000000", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "good"
    assert body["scoreBand"] == "A"


def test_credit_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/brokers/credit/12-3456789")
    assert r.status_code == 401


def test_credit_path_max_length_enforced(mock_jwt_headers: dict[str, str]) -> None:
    overlong = "9" * 33  # max_length=32
    with TestClient(app) as client:
        r = client.get(f"/brokers/credit/{overlong}", headers=mock_jwt_headers)
    assert r.status_code == 422


def test_dea_path_max_length_enforced(mock_jwt_headers: dict[str, str]) -> None:
    # Path(min_length=1, max_length=64) — anything over 64 chars is 422.
    overlong = "A" * 65
    with TestClient(app) as client:
        r = client.get(f"/brokers/dea/{overlong}", headers=mock_jwt_headers)
    assert r.status_code == 422


@pytest.mark.parametrize("tax_id", ["12-3456789", "99-9999992"])  # a generic one, a sentinel
def test_broker_credit_lookup_logs_no_tax_id(mock_jwt_headers: dict[str, str], tax_id: str) -> None:
    # Covers the route's own structlog events (captured before the processors run): the handler
    # logs the lookup without a tax_id field. It does NOT cover the request path, which carries
    # the tax id: the middleware's bound `path` and uvicorn's access line are masked, and proven
    # in tests/logging_adr0005/test_masking.py (test_a_broker_lookup_writes_no_log_line_with_the_
    # raw_value, test_the_access_denied_line_of_a_refused_lookup_carries_no_raw_value).
    with capture_logs() as logs, TestClient(app) as client:
        r = client.get(f"/brokers/credit/{tax_id}", headers=mock_jwt_headers)
    assert r.status_code == 200
    lookups = [e for e in logs if e["event"] == "broker_credit_lookup"]
    assert lookups, "the lookup is still logged"
    assert tax_id not in repr(logs)
    assert all("tax_id" not in e for e in lookups)
