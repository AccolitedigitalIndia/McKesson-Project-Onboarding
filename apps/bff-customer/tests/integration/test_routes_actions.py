"""B1.9 POST /onboarding/{submission_id}/action — internal reviewer action.

Covers the four action types end-to-end through the HTTP surface plus
the contract's error matrix: discriminator validation (422), 404 for
unknown / foreign submission, 401 for unauth, and 409 idempotency on
double-approve / double-hold.

Per-action timeline and audit-log behavior is exercised at the unit
level in test_state_machine.py / test_activation.py — these tests
focus on wiring (FastAPI body dispatch, error codes, response shape).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.limiter import limiter
from app.main import app
from app.workflow import state_machine
from app.workflow.state_machine import OnboardingStep
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    limiter.reset()
    yield
    limiter.reset()


def _seed_submitted(customer_id: str = "cust-1", user_id: str = "user-qa") -> str:
    """Walk a session to submitted; return the minted submission_id."""
    state_machine.get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        state_machine.advance(customer_id, user_id, OnboardingStep(step))
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


def test_approve_returns_all_stages_complete(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve", "note": "LGTM"},
        )
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["submissionId"] == submission_id
    assert payload["currentStage"] == "activated"
    assert all(stage["status"] == "complete" for stage in payload["stages"])
    assert payload["completedAt"] is not None


def test_approve_twice_returns_409(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        first = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve"},
        )
        assert first.status_code == 200
        second = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve"},
        )
    assert second.status_code == 409
    # Static detail; the precise idempotency reason is logged server-side
    # rather than echoed back to the caller.
    assert second.json()["detail"] == "Action conflicts with prior state of this submission."


def test_request_info_does_not_change_timeline(mock_jwt_headers: dict[str, str]) -> None:
    # Audit-only: the timeline stays at its natural position. Server-side
    # the audit log grows; the FE has no GET surface for it.
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "request_info", "note": "Need W-9"},
        )
    assert r.status_code == 200, r.text
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.approved_at is None
    assert record.demo_failure_mode is None
    assert len(record.audit_log) == 1


def test_place_hold_blocks_compliance_review(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    # Set submitted_at far enough in the past that the compliance_review
    # stage's natural end_at has elapsed — that's when the simulator
    # surfaces the failure mode (matches existing test_compliance_hold
    # at-end-of-stage behavior in test_activation.py).
    from datetime import UTC, datetime, timedelta

    state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(seconds=20)
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "place_hold", "note": "Pending diligence"},
        )
    assert r.status_code == 200, r.text
    payload = r.json()
    by_id = {s["id"]: s for s in payload["stages"]}
    assert by_id["compliance_review"]["status"] == "blocked"


def test_place_hold_twice_returns_409(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "place_hold", "note": "first hold"},
        )
        second = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "place_hold", "note": "second hold"},
        )
    assert second.status_code == 409


def test_override_warning_records_verification_id(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={
                "actionType": "override_warning",
                "note": "Patel HIN auto-initiated; safe to override",
                "verificationId": "verif-patel-hin",
            },
        )
    assert r.status_code == 200, r.text
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.audit_log[0].verification_id == "verif-patel-hin"


def test_action_returns_404_for_unknown_submission(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/sub-nope/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve"},
        )
    assert r.status_code == 404


def test_action_returns_404_for_other_users_submission(
    mock_jwt_headers: dict[str, str], mock_other_user_headers: dict[str, str]
) -> None:
    # Cross-user access must collapse to 404, not 403, so existence of a
    # submission can't be probed from outside its owning user.
    submission_id = _seed_submitted(user_id="user-qa-other")
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve"},
        )
    assert r.status_code == 404


def test_action_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/sub-anything/action",
            json={"actionType": "approve"},
        )
    assert r.status_code == 401


def test_action_csr_scope_under_demo_mode(
    mock_jwt_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Under DEMO_MODE the route passes csr_scope=True to record_action,
    # so any authed user can act on any submission. The audit log entry
    # must still record the *real* signed-in user (mock_jwt_headers →
    # user-qa), not the seed owner (user-qa-other) — the relaxation is
    # ownership-only, not actor identity.
    monkeypatch.setenv("DEMO_MODE", "true")
    submission_id = _seed_submitted(user_id="user-qa-other")
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "approve", "note": "Cross-user demo approval."},
        )
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert len(record.audit_log) == 1
    assert record.audit_log[0].action_type.value == "approve"
    assert record.audit_log[0].actor_user_id == "user-qa"


def test_request_info_without_note_returns_422(mock_jwt_headers: dict[str, str]) -> None:
    # Discriminated-union validation rejects missing required fields
    # before the route runs — so the response status would be 422 even
    # for a non-existent submission_id (no auth/state lookup needed).
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "request_info"},
        )
    assert r.status_code == 422


def test_override_warning_without_verification_id_returns_422(
    mock_jwt_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "override_warning", "note": "override"},
        )
    assert r.status_code == 422


def test_unknown_action_type_returns_422(mock_jwt_headers: dict[str, str]) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.post(
            f"/onboarding/{submission_id}/action",
            headers=mock_jwt_headers,
            json={"actionType": "delete_everything"},
        )
    assert r.status_code == 422
