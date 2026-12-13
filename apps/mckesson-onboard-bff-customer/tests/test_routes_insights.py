"""GET /insights/{customer_id} — B1.3 endpoint backing the AIInsightCard."""

from __future__ import annotations

from app.main import app
from fastapi.testclient import TestClient


def test_get_insights_returns_patel_hero(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/insights/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    assert len(body) >= 1
    item = body[0]
    assert item["customerId"] == "cust-patel-ophthalmology"
    assert item["type"] in {"suggestion", "warning", "info"}
    assert isinstance(item["summaryBullets"], list)
    assert len(item["summaryBullets"]) >= 1


def test_get_insights_returns_404_for_unknown_customer(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/insights/nope-not-real", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_get_insights_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/insights/cust-patel-ophthalmology")
    assert r.status_code == 401


def test_get_insights_returns_data_for_every_fixture_customer(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Acceptance from B1.3: every endpoint hydrates the UI store for the
    # corresponding step. The AIInsightCard renders nothing on an empty
    # response, so a missing fixture for any of the 5 demo customers
    # would silently degrade the demo.
    expected = {
        "cust-patel-ophthalmology",
        "cust-midwest-health-alliance",
        "cust-novamed-gpo",
        "cust-riverside-care",
        "cust-horizon-medical-supply",
    }
    with TestClient(app) as client:
        for customer_id in expected:
            r = client.get(f"/insights/{customer_id}", headers=mock_jwt_headers)
            assert r.status_code == 200, customer_id
            body = r.json()
            assert len(body) >= 1, customer_id
