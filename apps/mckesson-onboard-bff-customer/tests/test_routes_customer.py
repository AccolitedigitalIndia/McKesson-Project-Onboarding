"""GET /customer/{id} and GET /customers."""

from __future__ import annotations

import pytest
from app.main import app
from app.workflow import state_machine
from app.workflow.state_machine import OnboardingStep
from fastapi.testclient import TestClient
from shared_api.schemas import (
    ApproveAction,
    InternalActionType,
    PlaceHoldAction,
)

# customers_store and state_machine stores are reset between tests by the
# autouse fixtures in tests/conftest.py; customer mutation via patch_business_info.


def _seed_submitted(customer_id: str, user_id: str = "user-qa") -> str:
    """Walk the state machine to `submitted` and return the minted submission_id."""
    state_machine.get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        state_machine.advance(customer_id, user_id, OnboardingStep(step))
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


def test_get_customer_returns_patel_hero(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == "cust-patel-ophthalmology"
    assert body["archetype"] == "independent_pharmacy"
    assert "Patel" in body["businessInfo"]["legalName"]
    # Verifications flow through from the customer store (seeded from
    # customers.json on first access). The scripted HIN warning is the
    # canonical demo case from the Figma frame.
    by_type = {v["type"]: v for v in body["verifications"]}
    assert by_type["hin"]["status"] == "warning"


def test_get_customer_reflects_engine_overlay_after_validation_call(
    mock_jwt_headers: dict[str, str],
    patch_business_info,
) -> None:
    # /validation upserts engine-derived records into the customer store.
    # A subsequent /customer read should surface those same records —
    # store-backed reads see runtime activity, not just fixture data.
    # Plant a broken DEA so the engine actually has something to write.
    patch_business_info("cust-patel-ophthalmology", dea=None)
    with TestClient(app) as client:
        client.get("/validation/cust-patel-ophthalmology", headers=mock_jwt_headers)
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    by_type = {v["type"]: v for v in r.json()["verifications"]}
    # Engine wrote because DEA was missing.
    assert by_type["dea"]["source"] == "workflow_engine"
    assert by_type["dea"]["status"] == "failed"
    # Untouched broker entries survive — the engine is a complainer,
    # not a verifier, so it leaves passing fields alone.
    assert by_type["state_license"]["source"] == "lexisnexis"
    assert by_type["hin"]["source"] == "hibicc"
    assert by_type["hin"]["status"] == "warning"


def test_get_customer_returns_404_for_unknown_id(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/customer/nope-not-real", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_get_customer_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology")
    assert r.status_code == 401


def test_list_customers_returns_all_archetypes(mock_jwt_headers: dict[str, str]) -> None:
    # Regression for the M1.3 gap that drove C8 — pipeline view depends on
    # a list endpoint that surfaces one customer per archetype.
    with TestClient(app) as client:
        r = client.get("/customers", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    assert len(body) >= 5
    archetypes = {c["archetype"] for c in body}
    expected = {"healthcare_network", "gpo", "independent_pharmacy", "ltc_facility", "other"}
    assert expected.issubset(archetypes)


def test_list_customers_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/customers")
    assert r.status_code == 401


def test_get_customer_does_not_mutate_fixture_cache(mock_jwt_headers: dict[str, str]) -> None:
    # Two successive reads must see identical payloads — guards against a
    # bug where a caller mutates the returned profile and corrupts the
    # lru_cached fixture for the next reader.
    with TestClient(app) as client:
        first = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
        second = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert first.json() == second.json()


# B1.9 follow-on: currentSubmission projection on the customer surface.
# Lets the M1 dashboard read submission state without a second round-trip
# to resolve submission_id from customer_id.


def test_get_customer_returns_null_current_submission_when_no_session(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Default fixture state — no session has been started, so the customer
    # is in the `draft` lifecycle from the dashboard's perspective.
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["currentSubmission"] is None


def test_get_customer_returns_submitted_status_after_walk_to_submitted(
    mock_jwt_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted("cust-patel-ophthalmology")
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    cs = r.json()["currentSubmission"]
    assert cs is not None
    assert cs["submissionId"] == submission_id
    assert cs["status"] == "submitted"
    # currentStage comes from the activation simulator — first stage is
    # `queued` immediately after submit.
    assert cs["currentStage"] in {"queued", "broker_checks"}
    assert cs["approvedAt"] is None


def test_get_customer_returns_in_review_status_after_place_hold(
    mock_jwt_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted("cust-patel-ophthalmology")
    state_machine.record_action(
        submission_id,
        "user-qa",
        PlaceHoldAction(
            action_type=InternalActionType.place_hold,
            note="needs compliance review",
        ),
    )
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["currentSubmission"]["status"] == "in_review"


def test_get_customer_returns_approved_status_after_approve(
    mock_jwt_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted("cust-patel-ophthalmology")
    state_machine.record_action(
        submission_id,
        "user-qa",
        ApproveAction(action_type=InternalActionType.approve, note="LGTM"),
    )
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    cs = r.json()["currentSubmission"]
    assert cs["status"] == "approved"
    # currentStage on approval flips to the terminal `activated` stage —
    # see activation._approved_response.
    assert cs["currentStage"] == "activated"
    assert cs["approvedAt"] is not None


def test_list_customers_projects_current_submission_per_entry(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Only Patel has a session; other fixture customers should still come
    # back with currentSubmission == null.
    _seed_submitted("cust-patel-ophthalmology")
    with TestClient(app) as client:
        r = client.get("/customers", headers=mock_jwt_headers)
    assert r.status_code == 200
    by_id = {c["id"]: c for c in r.json()}
    assert by_id["cust-patel-ophthalmology"]["currentSubmission"]["status"] == "submitted"
    # Pick any non-Patel fixture and confirm null.
    for cid, c in by_id.items():
        if cid != "cust-patel-ophthalmology":
            assert c["currentSubmission"] is None
            break
    else:
        pytest.fail("expected at least one non-Patel fixture customer")


def test_get_customer_surfaces_session_regardless_of_owner(
    mock_jwt_headers: dict[str, str],
) -> None:
    # /customer/{id} is an M1 CSR-facing endpoint — a reviewer needs to
    # see the customer's submission state regardless of which user owns
    # the session record (e.g. seeded under `user-qa` but read by a
    # CSR with a different JWT). The (customer_id, user_id) ACL stays in
    # place on the customer-self-service write paths; this read path
    # deliberately bypasses it via state_machine.get_session_for_customer.
    _seed_submitted("cust-patel-ophthalmology", user_id="user-qa-other")
    with TestClient(app) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    cs = r.json()["currentSubmission"]
    assert cs is not None
    assert cs["status"] == "submitted"
