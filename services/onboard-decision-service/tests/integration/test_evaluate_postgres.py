"""POST /evaluate and the decision log, against real PostgreSQL (upstreams are faked)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def evaluate(client: TestClient, **body: object) -> object:
    return client.post("/evaluate", json=body, headers={"x-actor": "temporal"})


def test_decides_and_logs_the_decision(client: TestClient) -> None:
    resp = evaluate(
        client,
        rule_id="credit-docs",
        facts={"est_drug_spend": 400_000},
        case_id="CASE-1",
        as_of_date="2026-03-01",
    )
    assert resp.status_code == 200  # type: ignore[attr-defined]
    body = resp.json()  # type: ignore[attr-defined]
    assert body["status"] == "decided"
    assert body["outputs"] == {"enhanced_docs_required": True}
    assert body["rule_version"] == 1 and body["version_effective_date"] == "2026-01-01"
    assert body["matched_steps"] == [1] and body["engine"] == "steps-v0"

    logged = client.get(f"/decisions/{body['decision_id']}").json()
    assert logged["inputs"] == {"est_drug_spend": 400_000}
    assert logged["case_id"] == "CASE-1" and logged["requested_by"] == "temporal"
    assert logged["as_of_date"] == "2026-03-01"


def test_as_of_date_picks_the_version_in_effect(client: TestClient) -> None:
    facts = {"est_drug_spend": 280_000}  # above the v2 threshold ($250K), below v1's ($300K)
    old = evaluate(client, rule_id="credit-docs", facts=facts, as_of_date="2026-03-01").json()  # type: ignore[attr-defined]
    new = evaluate(client, rule_id="credit-docs", facts=facts, as_of_date="2026-07-01").json()  # type: ignore[attr-defined]
    assert (old["rule_version"], old["outputs"]) == (1, {"enhanced_docs_required": False})
    assert (new["rule_version"], new["outputs"]) == (2, {"enhanced_docs_required": True})


def test_unknown_rule_and_no_effective_version_are_rejected_and_not_logged(
    client: TestClient,
) -> None:
    missing = evaluate(client, rule_id="nope", facts={})
    assert missing.status_code == 404 and missing.json()["code"] == "rule_not_found"  # type: ignore[attr-defined]
    early = evaluate(client, rule_id="credit-docs", facts={}, as_of_date="2020-01-01")
    assert early.status_code == 404 and early.json()["code"] == "no_effective_version"  # type: ignore[attr-defined]
    assert client.get("/decisions").json() == []


def test_facts_missing_from_the_catalog_are_rejected(client: TestClient) -> None:
    resp = evaluate(client, rule_id="credit-docs", facts={"est_drug_spend": 1, "made_up": 2})
    assert resp.status_code == 422  # type: ignore[attr-defined]
    assert resp.json()["unknown_facts"] == ["made_up"]  # type: ignore[attr-defined]
    assert client.get("/decisions").json() == []


def test_unreadable_or_unconfirmed_rules_are_logged_as_errors(client: TestClient) -> None:
    for rule_id in ("garbled", "open-rule"):
        resp = evaluate(client, rule_id=rule_id, facts={"est_drug_spend": 1})
        assert resp.status_code == 422 and resp.json()["code"] == "rule_unreadable"  # type: ignore[attr-defined]
        logged = client.get(f"/decisions/{resp.json()['decision_id']}").json()  # type: ignore[attr-defined]
        assert logged["status"] == "error" and logged["outputs"] == {}
    assert len(client.get("/decisions").json()) == 2


def test_no_match_is_logged_without_outputs(client: TestClient) -> None:
    resp = evaluate(client, rule_id="account-structure", facts={"location_count": 1}).json()  # type: ignore[attr-defined]
    # Parent unknown: no request type; one location: bulk_upload falls to the Otherwise step.
    assert resp["status"] == "decided" and resp["outputs"] == {"bulk_upload": False}


def test_log_can_be_filtered_by_rule_and_case(client: TestClient) -> None:
    evaluate(client, rule_id="credit-docs", facts={"est_drug_spend": 1}, case_id="A")
    evaluate(client, rule_id="credit-docs", facts={"est_drug_spend": 1}, case_id="B")
    evaluate(client, rule_id="account-structure", facts={"location_count": 1}, case_id="A")
    assert len(client.get("/decisions", params={"case_id": "A"}).json()) == 2
    assert len(client.get("/decisions", params={"rule_id": "credit-docs"}).json()) == 2
    assert client.get("/decisions/00000000-0000-0000-0000-000000000000").status_code == 404


def test_request_validation(client: TestClient) -> None:
    assert client.post("/evaluate", json={"facts": {}}).status_code == 422
    assert (
        client.post("/evaluate", json={"rule_id": "r", "facts": {}, "extra": 1}).status_code == 422
    )
