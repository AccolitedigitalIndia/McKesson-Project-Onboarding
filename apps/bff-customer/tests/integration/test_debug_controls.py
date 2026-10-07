"""B1.7 cross-route override integration tests.

Verifies that flipping a /debug/controls switch changes the observable
behavior of each consuming route (documents, brokers, intake,
onboarding/status) without touching the consuming routes' own tests.

The autouse `_clear_debug_controls` fixture (conftest.py) keeps these
isolated; tests apply state via the public PUT endpoint to mirror what
a facilitator would actually do.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from app.limiter import limiter
from app.main import create_app
from app.routes import documents as documents_module
from app.workflow import state_machine
from app.workflow.state_machine import OnboardingStep
from fastapi.testclient import TestClient


# Owned by this file (rather than conftest) because conftest.py's autouse
# default delenvs DEMO_MODE for the project at large, and these tests
# need it on so the conditional debug-router registration in main.py
# include this file's exercises in the ASGI app. Same rationale in
# test_routes_debug.py.
@pytest.fixture(autouse=True)
def _enable_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture(autouse=True)
def _clear_upload_store() -> Iterator[None]:
    documents_module._UPLOAD_STORE.clear()
    yield
    documents_module._UPLOAD_STORE.clear()


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


def _put_controls(client: TestClient, headers: dict[str, str], **fields: object) -> None:
    r = client.put("/debug/controls", headers=headers, json=fields)
    assert r.status_code == 200, r.text


def _delete_controls(client: TestClient, headers: dict[str, str]) -> None:
    r = client.delete("/debug/controls", headers=headers)
    assert r.status_code == 200, r.text


def _upload_pdf(
    client: TestClient,
    headers: dict[str, str],
    *,
    filename: str = "license.pdf",
    customer_id: str = "cust-patel-ophthalmology",
) -> str:
    files = {"file": (filename, b"%PDF-1.4 stub", "application/pdf")}
    r = client.post(
        "/documents/upload",
        headers=headers,
        files=files,
        data={"customer_id": customer_id},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["uploadId"])


def _backdate_upload(upload_id: str, seconds: int) -> None:
    """Force the elapsed-time window past the validating phase."""
    documents_module._UPLOAD_STORE[upload_id].created_at = datetime.now(UTC) - timedelta(
        seconds=seconds
    )


def _seed_submitted(customer_id: str = "cust-1", user_id: str = "user-qa") -> str:
    state_machine.get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        state_machine.advance(customer_id, user_id, OnboardingStep(step))
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


# ---------------------------------------------------------------------------
# documents — document_rejection tri-state
# ---------------------------------------------------------------------------


def test_document_rejection_true_forces_issues_detected(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Happy-named upload + override true → terminal issues_detected.
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, documentRejection=True)
        upload_id = _upload_pdf(client, mock_jwt_headers, filename="license.pdf")
        _backdate_upload(upload_id, 5)
        r = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
    body = r.json()
    assert body["status"] == "issues_detected"
    assert len(body["issues"]) >= 1


def test_document_rejection_false_forces_ready_despite_filename(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Filename trigger _REJECT.pdf would naturally go to issues_detected.
    # override=False suppresses it and the upload terminates as ready.
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, documentRejection=False)
        upload_id = _upload_pdf(client, mock_jwt_headers, filename="license_REJECT.pdf")
        _backdate_upload(upload_id, 5)
        r = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
    body = r.json()
    assert body["status"] == "ready"
    assert body["issues"] == []


def test_document_rejection_none_uses_filename_logic(
    mock_jwt_headers: dict[str, str],
) -> None:
    # No override: _REJECT.pdf still issues_detected; happy-named still ready.
    with TestClient(create_app()) as client:
        reject_id = _upload_pdf(client, mock_jwt_headers, filename="license_REJECT.pdf")
        ready_id = _upload_pdf(client, mock_jwt_headers, filename="other.pdf")
        _backdate_upload(reject_id, 5)
        _backdate_upload(ready_id, 5)
        r1 = client.get(f"/documents/{reject_id}", headers=mock_jwt_headers)
        r2 = client.get(f"/documents/{ready_id}", headers=mock_jwt_headers)
    assert r1.json()["status"] == "issues_detected"
    assert r2.json()["status"] == "ready"


# ---------------------------------------------------------------------------
# brokers — per-broker overrides
# ---------------------------------------------------------------------------


def test_dea_status_override_failure_returns_canned_failure(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Override forces expired for any id (here, an unknown one).
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, deaStatus="expired")
        r = client.get("/brokers/dea/AB1234567", headers=mock_jwt_headers)
    body = r.json()
    assert body["status"] == "expired"
    assert body["registrantName"] == "Demo Override - Expired"
    assert body["expiresOn"] == "2024-12-31"


def test_dea_status_override_valid_suppresses_sentinel(
    mock_jwt_headers: dict[str, str],
) -> None:
    # XP9999999 is the expired sentinel; override=valid wins over it.
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, deaStatus="valid")
        r = client.get("/brokers/dea/XP9999999", headers=mock_jwt_headers)
    body = r.json()
    assert body["status"] == "valid"


def test_dea_sentinel_still_works_with_override_off(
    mock_jwt_headers: dict[str, str],
) -> None:
    # No override: sentinel logic still fires (regression guard for
    # "kept alongside" decision).
    with TestClient(create_app()) as client:
        r = client.get("/brokers/dea/XP9999999", headers=mock_jwt_headers)
    assert r.json()["status"] == "expired"


def test_accreditation_override_returns_canned_failure(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, accreditationStatus="not_found")
        r = client.get("/brokers/accreditation/1234567890", headers=mock_jwt_headers)
    assert r.json()["status"] == "not_found"


def test_credit_override_returns_canned_failure(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, creditStatus="poor")
        r = client.get("/brokers/credit/12-3456789", headers=mock_jwt_headers)
    body = r.json()
    assert body["status"] == "poor"
    assert body["scoreBand"] == "C"


# ---------------------------------------------------------------------------
# intake/classify — synthetic Claude timeout
# ---------------------------------------------------------------------------

# Trips the deterministic classifier into `needs_clarification`: no
# regulated identifiers (DEA / NPI / state license) and a legal name
# that doesn't match any keyword rule (rules/archetype_classifier.py
# _KEYWORD_RULES). When the classifier hands off, routes/intake.py
# enters its evaluate_exception block — the seam the claude_timeout
# override short-circuits.
_AMBIGUOUS_BODY = {
    "legalName": "Regional Medical Group",
    "taxId": "12-3456789",
}


@patch("app.workflows.runtime.call_claude")
def test_claude_timeout_short_circuits_intake_classify(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Override flipped on: ambiguous request must short-circuit before
    # call_claude is reached, and surface the deterministic fallback at
    # `low` confidence.
    with TestClient(create_app()) as client:
        _put_controls(client, mock_jwt_headers, claudeTimeout=True)
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["confidence"] == "low"
    mock_call.assert_not_called()


@patch("app.workflows.runtime.call_claude")
def test_claude_timeout_off_lets_normal_flow_proceed(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # No override: ambiguous body reaches the LLM seam (mocked).
    from anthropic.types import Message, ToolUseBlock, Usage

    mock_call.return_value = Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-5-20250929",
        content=[
            ToolUseBlock(
                type="tool_use",
                id="toolu_test",
                name="commit_archetype",
                input={
                    "archetype": "healthcare_network",
                    "confidence": "medium",
                    "reasoning": "Network-shaped legal name.",
                },
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=200, output_tokens=40),
    )
    with TestClient(create_app()) as client:
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["confidence"] == "medium"  # via the mocked LLM
    mock_call.assert_called_once()


# ---------------------------------------------------------------------------
# onboarding/status — activation override
# ---------------------------------------------------------------------------


def test_activation_override_failure_wins_over_record_value(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Submit with broker_timeout payload, then PUT compliance_hold —
    # /status reflects the override on the next poll.
    with TestClient(create_app()) as client:
        state_machine.get_or_create("cust-1", "user-demo")
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "broker_timeout"},
        )
        submission_id = submit_r.json()["submissionId"]

        _put_controls(client, mock_jwt_headers, activationFailure="compliance_hold")
        # Backdate so the timeline is past the compliance_review window.
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=20
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    body = r.json()
    assert body["currentStage"] == "compliance_review"
    by_id = {s["id"]: s for s in body["stages"]}
    assert by_id["compliance_review"]["status"] == "blocked"


def test_activation_override_happy_clears_record_value(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Submit with compliance_hold, then PUT activationFailure=happy —
    # /status shows a clean timeline (no failure_reason, no blocked stage).
    with TestClient(create_app()) as client:
        state_machine.get_or_create("cust-1", "user-demo")
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "compliance_hold"},
        )
        submission_id = submit_r.json()["submissionId"]

        _put_controls(client, mock_jwt_headers, activationFailure="happy")
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=30
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    body = r.json()
    assert body["currentStage"] == "activated"
    assert body["completedAt"] is not None
    for stage in body["stages"]:
        assert stage["status"] == "complete"
        assert stage.get("failureReason") is None


def test_activation_override_clears_to_record_value(
    mock_jwt_headers: dict[str, str],
) -> None:
    # After clearing the override, /status falls back to the record's
    # stamped demo_failure_mode.
    with TestClient(create_app()) as client:
        state_machine.get_or_create("cust-1", "user-demo")
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "compliance_hold"},
        )
        submission_id = submit_r.json()["submissionId"]

        _put_controls(client, mock_jwt_headers, activationFailure="happy")
        _delete_controls(client, mock_jwt_headers)
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=20
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    body = r.json()
    assert body["currentStage"] == "compliance_review"
    by_id = {s["id"]: s for s in body["stages"]}
    assert by_id["compliance_review"]["status"] == "blocked"


def test_activation_override_no_payload_uses_override(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Submit with no payload demo_failure_mode; override fills in.
    with TestClient(create_app()) as client:
        state_machine.get_or_create("cust-1", "user-demo")
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1"},
        )
        submission_id = submit_r.json()["submissionId"]

        _put_controls(client, mock_jwt_headers, activationFailure="activation_failure")
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=30
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    body = r.json()
    by_id = {s["id"]: s for s in body["stages"]}
    assert by_id["account_provisioning"]["status"] == "failed"


def test_activation_override_broker_timeout_wins_over_record(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Pin the third failure mode end-to-end (the other two are covered
    # above): submit stamps compliance_hold, override forces broker_timeout,
    # /status reflects broker_timeout — the broker_checks stage failed
    # at t=10s with the documented failureReason.
    with TestClient(create_app()) as client:
        state_machine.get_or_create("cust-1", "user-demo")
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "compliance_hold"},
        )
        submission_id = submit_r.json()["submissionId"]

        _put_controls(client, mock_jwt_headers, activationFailure="broker_timeout")
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=12
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    body = r.json()
    assert body["currentStage"] == "broker_checks"
    by_id = {s["id"]: s for s in body["stages"]}
    assert by_id["broker_checks"]["status"] == "failed"
    assert "Broker check timed out" in by_id["broker_checks"]["failureReason"]
