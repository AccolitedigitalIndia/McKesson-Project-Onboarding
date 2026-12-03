"""B1.6 onboarding save / submit / status routes.

Covers happy paths, idempotent submit, ownership 404 (not 403), the
DEMO_MODE-gated demo_failure_mode path, and the activation timeline as
seen through the HTTP surface (timeline progression is asserted in
test_activation.py — the route tests focus on wiring).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import anthropic
import httpx
import pytest
from anthropic.types import Message, ToolUseBlock, Usage
from app.limiter import limiter
from app.main import app
from app.workflow import state_machine
from fastapi.testclient import TestClient

# Submit-route tests mock `send_invite_email`, so the recipient value is
# opaque to the route — it's just relayed through SubmitRequest, and the
# non-deliverable filter inside the helper never runs. Pick an RFC 2606
# reserved `.example` TLD: not a real mailbox (privacy), still passes
# Pydantic EmailStr validation (`.invalid`/`.test` would fail there).
_TEST_INVITE_RECIPIENT = "qa-recipient@bounteous.example"


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    # Each new route carries a per-endpoint cap (30/min save, 10/min
    # submit, 60/min status) and the limiter is a module-level singleton
    # so without this reset, tests run sequentially exhaust the budgets.
    # Mirrors test_rate_limit.py's pattern.
    limiter.reset()
    yield
    limiter.reset()


# ---------------------------------------------------------------------------
# /onboarding/save
# ---------------------------------------------------------------------------


def test_save_creates_session_and_persists_fields(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-patel",
        "step": "intake",
        "data": {"legalName": "Patel Ophthalmology", "taxId": "12-3456789"},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["customerId"] == "cust-patel"
    assert payload["currentStep"] == "intake"
    assert "updatedAt" in payload
    # Pre-classification: no archetype on the session, so the engine is
    # skipped and confidence_score is omitted.
    assert payload["confidenceScore"] is None

    # Verify state-machine state directly.
    record = state_machine._SESSION_STORE["cust-patel"]
    assert record.fields == {"legalName": "Patel Ophthalmology", "taxId": "12-3456789"}


def test_save_falls_back_to_stored_customer_archetype(
    mock_jwt_headers: dict[str, str],
) -> None:
    # /save against an existing customer must fire the engine without
    # requiring a prior /intake/classify on the session — the customer's
    # archetype is already known from the customer store, so /intake
    # classification is only relevant for brand-new customers.
    # Patel is independent_pharmacy in the store. Send a payload with
    # only the basic fields and confirm the engine flags the missing
    # regulatory identifiers (npi/dea/state_license_number/expiry).
    from shared_api.schemas import ClassificationConfidence

    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel Ophthalmology", "tax_id": "12-3456789"},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert isinstance(payload["confidenceScore"], float)
    # Aggregator caps at medium when required fields are missing.
    assert payload["confidenceScore"] <= 0.7

    # The session's classifier confidence is NOT mutated by the engine
    # output — record.confidence stays at whatever /intake/classify
    # stamped (None here, since no classify ran). Writing the engine's
    # aggregate back would let cap-at-medium poison subsequent saves
    # even after the user fixes the missing field.
    record = state_machine._SESSION_STORE["cust-patel-ophthalmology"]
    assert record.confidence is None
    _ = ClassificationConfidence  # keep import live for parity with other tests


def test_save_confidence_recovers_when_missing_fields_are_supplied(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Regression: an earlier implementation wrote the engine's aggregate
    # confidence back into record.confidence and fed that as the next
    # call's classifier_confidence input. compute_confidence only
    # tightens — once medium, the score could never recover even if the
    # user fixed the missing fields. Pin the recovery here.
    with TestClient(app) as client:
        partial = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-patel-ophthalmology",
                "step": "intake",
                "data": {"legal_name": "Patel"},
            },
        )
        assert partial.status_code == 200
        assert partial.json()["confidenceScore"] == 0.7  # capped, missing required fields

        # Send the rest of the required-field set so the engine has no
        # missing_required_field exceptions to flag. Saves are
        # cumulative on the session — these merge with `legal_name`
        # from the first call.
        complete = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-patel-ophthalmology",
                "step": "intake",
                "data": {
                    "tax_id": "12-3456789",
                    "npi": "1234567893",
                    "dea": "DE9876543",
                    "state_license_number": "123456",
                    "state_license_expiry": "2027-06-30",
                    "address_line_1": "1234 Medical Center Drive",
                    "city": "San Francisco",
                    "state": "CA",
                    "zip": "94102",
                    "phone": "+15551234567",
                    "email": "dr.patel@patelretina.example",
                    "contact_first_name": "Amit",
                    "contact_last_name": "Patel",
                    "contact_title": "Owner",
                    "contact_phone": "+15551234567",
                    "contact_email": "dr.patel@patelretina.example",
                },
            },
        )
        assert complete.status_code == 200
        # All required fields present now — engine has no exceptions, so
        # aggregator passes the classifier confidence (high) through.
        assert complete.json()["confidenceScore"] == 0.9


def test_save_session_archetype_takes_precedence_over_stored(
    mock_jwt_headers: dict[str, str],
) -> None:
    # When /intake/classify (eventually) writes archetype to the session,
    # that value must win over the stored customer's archetype — the
    # classifier may have updated the customer's category and the engine
    # should follow. Pin precedence by seeding a different session
    # archetype than Patel's stored independent_pharmacy.
    from shared_api.schemas import ArchetypeEnum, ClassificationConfidence

    state_machine.get_or_create("cust-patel-ophthalmology", "user-qa")
    state_machine.set_archetype(
        "cust-patel-ophthalmology",
        "user-qa",
        ArchetypeEnum.gpo,
        ClassificationConfidence.high,
    )
    # GPO requires gln + hin, neither of which is on the body. Engine
    # should produce missing_required_field exceptions for those —
    # different from what independent_pharmacy would produce.
    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel"},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-patel-ophthalmology"]
    # Session archetype unchanged by /save; engine ran against gpo, not
    # the stored independent_pharmacy.
    assert record.archetype == ArchetypeEnum.gpo


def test_save_advances_step_when_body_step_is_next(mock_jwt_headers: dict[str, str]) -> None:
    # First save creates session at intake. Second save with step=verify
    # advances by exactly one step — the state machine's strict
    # step-by-step rule is enforced through advance().
    with TestClient(app) as client:
        r1 = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "verify", "data": {"npi": "1234567890"}},
        )
    assert r2.status_code == 200
    assert r2.json()["currentStep"] == "verify"


def test_save_rejects_forward_jump_over_intermediate_steps(
    mock_jwt_headers: dict[str, str],
) -> None:
    # New session is at intake. Asking to save at "documents" skips
    # `verify` — the state machine refuses, route surfaces 409 with a
    # static detail (the structural error message is logged server-side
    # so the response body doesn't leak the session's current_step).
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "documents", "data": {}},
        )
    assert r.status_code == 409
    assert r.json()["detail"] == "Invalid step transition for this onboarding session."


def test_save_rejects_unknown_step(mock_jwt_headers: dict[str, str]) -> None:
    # Pydantic enum validation rejects the value before the route body runs.
    # The response detail is FastAPI's standard array-of-errors shape;
    # we assert Pydantic flagged the `step` field rather than parsing
    # an exact message format that could shift across Pydantic versions.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "not-a-step", "data": {}},
        )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("step" in err.get("loc", []) for err in detail), detail


def test_save_routes_documents_to_record_document(mock_jwt_headers: dict[str, str]) -> None:
    # documents is a top-level field on SaveRequest, not a magic key
    # in `data`. The route walks the list and calls record_document for
    # each entry; the field bag is for scalar fields only.
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": ["upl-aaa", "upl-bbb"],
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.documents == ["upl-aaa", "upl-bbb"]
    # documents is tracked separately — not in the field bag.
    assert "documents" not in record.fields


def test_save_rejects_non_list_documents(mock_jwt_headers: dict[str, str]) -> None:
    # Top-level documents must be a list — Pydantic rejects a string here.
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": "upl-not-a-list",
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422


# Cap tests come in pairs: one-past-cap (must reject, 422) and at-cap
# (must accept, 200). Keeping both pinned makes a future cap change
# obvious — a tightening would flip the at-cap test to red, a
# loosening would flip the past-cap test to green.


def test_save_rejects_oversized_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    # CWE-400 guard: the in-memory session store is keyed on customer_id,
    # so an unbounded id is a memory-exhaustion vector. 64-char Pydantic
    # cap rejects at validation time before the route body runs.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "c" * 65, "step": "intake", "data": {}},
        )
    assert r.status_code == 422


def test_save_accepts_64_char_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "c" * 64, "step": "intake", "data": {}},
        )
    assert r.status_code == 200


def test_save_rejects_oversized_data_dict(mock_jwt_headers: dict[str, str]) -> None:
    # 64-entry cap on data dict (Pydantic max_length).
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {f"f{i}": "x" for i in range(65)},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422


def test_save_accepts_64_entry_data_dict(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {f"f{i:02d}": "v" for i in range(64)},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200


def test_save_rejects_4097_char_string_value(mock_jwt_headers: dict[str, str]) -> None:
    # Per-value 4096-char cap inside _persist_data — Pydantic v2 doesn't
    # natively constrain dict values, so a single field carrying 100MB
    # would otherwise pin _SESSION_STORE memory.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {"legalName": "x" * 4097},
            },
        )
    assert r.status_code == 422


def test_save_accepts_4096_char_string_value(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {"notes": "x" * 4096},
            },
        )
    assert r.status_code == 200


def test_save_rejects_oversized_field_name(mock_jwt_headers: dict[str, str]) -> None:
    # Field-name cap: 64 chars. A pathologically long key is rare in
    # practice but cheap to defend against.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {"k" * 65: "v"},
            },
        )
    assert r.status_code == 422


def test_save_accepts_64_char_field_name(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {"k" * 64: "v"},
            },
        )
    assert r.status_code == 200


def test_save_rejects_too_many_documents(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": [f"upl-{i:03d}" for i in range(33)],
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422


def test_save_accepts_32_documents(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": [f"upl-{i:03d}" for i in range(32)],
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200


def test_save_rejects_oversized_upload_id(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": ["x" * 65],
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422


def test_save_accepts_64_char_upload_id(mock_jwt_headers: dict[str, str]) -> None:
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {},
        "documents": ["u" * 64],
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200


def test_save_rejects_list_value_in_data(mock_jwt_headers: dict[str, str]) -> None:
    # `data` is scalar-only (Pydantic union of str | int | float | bool |
    # None). Pre-restructure, lists slipped through under non-documents
    # keys and were caught by the route's scalar guard. Now Pydantic
    # rejects them at validation; assert the field-loc path rather than
    # the message format.
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {"notes": ["a", "b", "c"]},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("data" in err.get("loc", []) for err in detail), detail


def test_save_rejects_non_string_documents_entry(mock_jwt_headers: dict[str, str]) -> None:
    # Top-level documents is list[str]; a non-string entry (here, a
    # nested list) is rejected by Pydantic at validation.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {},
                "documents": [["upl-a", "upl-b"]],
            },
        )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("documents" in err.get("loc", []) for err in detail), detail


def test_save_silently_drops_archetype_string_value(mock_jwt_headers: dict[str, str]) -> None:
    # archetype is special-cased: the canonical path is /intake/classify
    # (which carries a confidence value the engine requires). Passing
    # archetype through /save's data is silently no-op'd with a
    # structlog hint so well-meaning frontends don't accidentally
    # overwrite a classifier-derived archetype.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "step": "intake",
                "data": {"archetype": "gpo", "legalName": "Patel Ophthalmology"},
            },
        )
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert "archetype" not in record.fields
    assert record.archetype is None
    # Non-archetype field still persisted.
    assert record.fields.get("legalName") == "Patel Ophthalmology"


def test_save_allows_backward_step(mock_jwt_headers: dict[str, str]) -> None:
    # Backward saves are data-only (no state advance) — the route returns 200
    # so the frontend can re-save an earlier step without being blocked.
    # Forward-jump enforcement is still covered by
    # test_save_rejects_forward_jump_over_intermediate_steps.
    with TestClient(app) as client:
        client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
        client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "verify", "data": {}},
        )
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
    assert r.status_code == 200
    # State should remain at verify — backward save must not roll back the machine.
    assert r.json()["currentStep"] == "verify"


def test_save_rejects_nested_object_value(mock_jwt_headers: dict[str, str]) -> None:
    # Pydantic's value-type union (str | int | float | bool | None)
    # rejects nested objects at validation. Older code
    # caught this in the route via the scalar guard with a "must be a
    # scalar" message; now the rejection moves up the stack and the
    # detail is FastAPI's standard validation-error array. Assert the
    # field path rather than a specific message format that could
    # shift across Pydantic versions.
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {"address": {"line1": "123 Main St"}},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("data" in err.get("loc", []) for err in detail), detail


def test_save_accepts_scalar_value_types(mock_jwt_headers: dict[str, str]) -> None:
    # Pin the allow-list: string/int/float/bool/null all flow through
    # to record_field. If this regresses, scalar onboarding fields stop
    # accepting valid input.
    body = {
        "customerId": "cust-1",
        "step": "intake",
        "data": {
            "legalName": "Patel Ophthalmology",
            "yearsInPractice": 12,
            "annualVolume": 1234.56,
            "isVerified": True,
            "secondaryDea": None,
        },
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.fields["yearsInPractice"] == 12
    assert record.fields["annualVolume"] == 1234.56
    assert record.fields["isVerified"] is True
    assert record.fields["secondaryDea"] is None


def test_save_returns_409_when_already_submitted(mock_jwt_headers: dict[str, str]) -> None:
    # Walk to submitted directly via the state machine, then try to save.
    state_machine.get_or_create("cust-1", "user-qa")
    for step in ("verify", "documents", "review", "submitted"):
        from app.workflow.state_machine import OnboardingStep

        state_machine.advance("cust-1", "user-qa", OnboardingStep(step))

    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "review", "data": {}},
        )
    assert r.status_code == 409
    assert "already submitted" in r.json()["detail"]


def test_save_returns_404_for_cross_user_session(
    mock_jwt_headers: dict[str, str], mock_other_user_headers: dict[str, str]
) -> None:
    # User A (the default mock token) creates the session; user B
    # attempts to save against the same customer_id and gets 404 — not
    # 403 — so the response can't be used to enumerate other users'
    # onboardings.
    with TestClient(app) as client:
        r1 = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/onboarding/save",
            headers=mock_other_user_headers,
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
    assert r2.status_code == 404


def test_save_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            json={"customerId": "cust-1", "step": "intake", "data": {}},
        )
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# /onboarding/save — exception_resolutions (LLM-resolved verify_customer_data)
# ---------------------------------------------------------------------------


def _suggest_next_steps_message(
    summary: str = "DEA registration is required for independent_pharmacy.",
    *,
    can_defer: bool = False,
) -> Message:
    return Message(
        id="msg_suggest",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=[
            ToolUseBlock(
                type="tool_use",
                id="tu_suggest",
                name="suggest_next_steps",
                input={
                    "summary": summary,
                    "steps": ["Obtain DEA Form 224", "Submit to local field office"],
                    "can_defer": can_defer,
                },
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=100, output_tokens=20),
    )


def _request_clarification_message() -> Message:
    return Message(
        id="msg_clarify",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=[
            ToolUseBlock(
                type="tool_use",
                id="tu_clarify",
                name="request_clarification",
                input={
                    "field": "state_license_number",
                    "question": "Which state issued the license?",
                    "candidate_values": ["CA", "NY"],
                },
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=100, output_tokens=20),
    )


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_returns_suggest_next_steps_resolution_for_missing_fields(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Patel's stored archetype is independent_pharmacy. A bare-bones save
    # is missing several required regulatory identifiers, so the engine
    # produces missing_required_field exceptions. Mock the LLM to return
    # a suggest_next_steps tool call; assert the response carries the
    # mapped resolution.
    mock_eval.return_value = _suggest_next_steps_message()

    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel Ophthalmology"},
        "resolveExceptions": True,
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert isinstance(payload["confidenceScore"], float)
    resolutions = payload["exceptionResolutions"]
    assert len(resolutions) == 1
    res = resolutions[0]
    assert res["kind"] == "suggest_next_steps"
    assert res["exceptionType"] == "missing_required_field"
    # fields list is server-attributed from the engine's exception list,
    # not from Claude's tool input.
    assert "dea" in res["fields"] or "npi" in res["fields"]
    assert res["canDefer"] is False
    assert "DEA" in res["summary"]
    assert mock_eval.call_count == 1  # one unique exception_type


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_returns_one_resolution_per_unique_exception_type(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Send a payload that triggers two distinct engine exception types:
    # missing_required_field (no dea/npi) + invalid_format (bad tax_id
    # regex). Mock returns a different tool shape per call.
    mock_eval.side_effect = [
        _suggest_next_steps_message(),
        _request_clarification_message(),
    ]

    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel", "tax_id": "not-a-valid-tax-id"},
        "resolveExceptions": True,
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    resolutions = payload["exceptionResolutions"]
    assert len(resolutions) == 2
    kinds = {res["kind"] for res in resolutions}
    assert kinds == {"suggest_next_steps", "request_clarification"}
    types = {res["exceptionType"] for res in resolutions}
    assert types == {"missing_required_field", "invalid_format"}
    assert mock_eval.call_count == 2

    # Pin the request_clarification → field-propagation contract: the
    # tool schema requires Claude to pick one field, and the mapper
    # must surface that pick (not the engine-attributed list) on the
    # resolution.
    clarification = next(r for r in resolutions if r["kind"] == "request_clarification")
    assert clarification["field"] == "state_license_number"
    assert clarification["question"] == "Which state issued the license?"
    assert clarification["candidateValues"] == ["CA", "NY"]


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_drops_clarification_when_llm_omits_field(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Defensive: the request_clarification tool schema requires `field`,
    # but a misbehaving LLM could emit a tool_use without it. The mapper
    # should drop the resolution (logged) rather than 500 the save or
    # echo a synthetic field.
    bad_message = Message(
        id="msg_bad",
        type="message",
        role="assistant",
        model="claude-sonnet-4-20250514",
        content=[
            ToolUseBlock(
                type="tool_use",
                id="tu_bad",
                name="request_clarification",
                input={"question": "is this thing on?", "candidate_values": []},
            )
        ],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=100, output_tokens=20),
    )
    mock_eval.return_value = bad_message

    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel"},
        "resolveExceptions": True,
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["exceptionResolutions"] == []


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_graceful_degradation_on_anthropic_error(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Per-type exceptions are caught by gather(return_exceptions=True),
    # so a single failing call drops just that resolution. Confidence
    # score still populates from the deterministic engine.
    mock_eval.side_effect = anthropic.APIConnectionError(
        request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    )

    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel"},
        "resolveExceptions": True,
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert isinstance(payload["confidenceScore"], float)
    assert payload["exceptionResolutions"] == []


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_skips_llm_when_engine_has_no_exceptions(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Happy-path: every required field present, no engine exceptions,
    # no LLM call. exception_resolutions stays empty without spending
    # tokens or thread budget.
    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {
            "legal_name": "Patel",
            "tax_id": "12-3456789",
            "npi": "1234567893",
            "dea": "DE9876543",
            "state_license_number": "123456",
            "state_license_expiry": "2027-06-30",
            "address_line_1": "1234 Medical Center Drive",
            "city": "San Francisco",
            "state": "CA",
            "zip": "94102",
            "phone": "+15551234567",
            "email": "dr.patel@patelretina.example",
            "contact_first_name": "Amit",
            "contact_last_name": "Patel",
            "contact_title": "Owner",
            "contact_phone": "+15551234567",
            "contact_email": "dr.patel@patelretina.example",
        },
        "resolveExceptions": True,
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["exceptionResolutions"] == []
    mock_eval.assert_not_called()


@patch("app.routes.onboarding.evaluate_exception_via_loop")
def test_save_skips_llm_when_resolve_exceptions_omitted(
    mock_eval: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Regression guard for the opt-in flag: same payload that produces
    # engine exceptions in test_save_returns_suggest_next_steps_resolution_for_missing_fields,
    # but with `resolveExceptions` omitted (the default-off path). The
    # LLM must not be invoked and exceptionResolutions must be empty,
    # even though the engine has surfaced validation_exceptions. If
    # someone removes the `body.resolve_exceptions and` guard, this
    # test fails.
    body = {
        "customerId": "cust-patel-ophthalmology",
        "step": "intake",
        "data": {"legal_name": "Patel Ophthalmology"},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["exceptionResolutions"] == []
    mock_eval.assert_not_called()


def test_save_skips_llm_when_archetype_unknown(mock_jwt_headers: dict[str, str]) -> None:
    # Brand-new customer with no archetype on session and no record in
    # the customer store: engine result is None, LLM path skipped.
    body = {
        "customerId": "cust-brand-new",
        "step": "intake",
        "data": {"legalName": "Some New Place"},
    }
    with TestClient(app) as client:
        r = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["confidenceScore"] is None
    assert payload["exceptionResolutions"] == []


# ---------------------------------------------------------------------------
# /onboarding/submit
# ---------------------------------------------------------------------------


def test_submit_auto_walks_from_intake_to_submitted(mock_jwt_headers: dict[str, str]) -> None:
    # Create at intake, submit directly — auto-walk handles the
    # remaining transitions so the frontend can call submit without
    # round-tripping each intermediate step.
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1"},
        )
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["submissionId"].startswith("sub-")
    assert payload["customerId"] == "cust-1"
    assert payload["statusUrl"] == f"/onboarding/{payload['submissionId']}/status"
    assert payload["executionHubUrl"].startswith("/onboarding/execution-hub?submissionId=")
    assert payload["executionHubUrl"].endswith(payload["submissionId"])


def test_submit_is_idempotent_about_submission_id(mock_jwt_headers: dict[str, str]) -> None:
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r1 = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1"},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1"},
        )
    assert r2.status_code == 200
    # Every field minted on the first call survives the second — pinning all
    # four guards against a regression where any one is recomputed (e.g. a
    # naive submitted_at = now() on each call would still pass the
    # submissionId check while breaking demo-stable status polling).
    assert r1.json()["submissionId"] == r2.json()["submissionId"]
    assert r1.json()["submittedAt"] == r2.json()["submittedAt"]
    assert r1.json()["statusUrl"] == r2.json()["statusUrl"]
    assert r1.json()["executionHubUrl"] == r2.json()["executionHubUrl"]


def test_submit_after_save_creates_full_submission(mock_jwt_headers: dict[str, str]) -> None:
    # End-to-end demo path: /save once at intake, then /submit. Auto-walk
    # carries the session through verify/documents/review/submitted.
    # Bare `cust-patel` is intentional — not a fixture id, so no archetype
    # is on file and the engine path is skipped. This test exercises the
    # /submit pipeline, not the engine; using a fixture id would couple
    # an unrelated subsystem.
    with TestClient(app) as client:
        save_r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-patel",
                "step": "intake",
                "data": {"legalName": "Patel Ophthalmology"},
            },
        )
        assert save_r.status_code == 200
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-patel"},
        )
    assert submit_r.status_code == 200
    payload = submit_r.json()
    assert payload["submissionId"].startswith("sub-")
    assert payload["statusUrl"] == f"/onboarding/{payload['submissionId']}/status"
    assert "submissionId=" + payload["submissionId"] in payload["executionHubUrl"]


def test_submit_returns_404_for_unknown_customer(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-nope"},
        )
    assert r.status_code == 404
    # Pin the wording so a future "not found" → "missing" rename doesn't
    # silently change the error contract observed by the frontend.
    assert "not found" in r.json()["detail"].lower()


def test_submit_returns_404_for_cross_user_session(
    mock_other_user_headers: dict[str, str],
) -> None:
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_other_user_headers,
            json={"customerId": "cust-1"},
        )
    assert r.status_code == 404


def test_submit_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.post("/onboarding/submit", json={"customerId": "cust-1"})
    assert r.status_code == 401


def test_submit_persists_demo_failure_mode_when_demo_mode_active(
    mock_jwt_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    # Under DEMO_MODE the route coerces the owner to "user-demo" — see
    # `_effective_user_id` in routes/onboarding.py — so the seeded
    # session must live there for /submit's lookup to find it.
    state_machine.get_or_create("cust-1", "user-demo")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "broker_timeout"},
        )
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.demo_failure_mode is not None
    assert record.demo_failure_mode.value == "broker_timeout"


def test_submit_silently_ignores_demo_failure_mode_outside_demo_mode(
    mock_jwt_headers: dict[str, str],
) -> None:
    # The autouse conftest fixture deletes DEMO_MODE — this is the
    # "deployed prod-like env" case. Field flows through the schema but
    # the route refuses to honor it.
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "compliance_hold"},
        )
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.demo_failure_mode is None


def test_submit_resubmit_with_new_failure_mode_overwrites(
    mock_jwt_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Last-writer-wins: idempotent re-submit with a different failure
    # mode replaces the prior setting. Lets a facilitator switch demo
    # paths mid-flight without reset()ing the session.
    monkeypatch.setenv("DEMO_MODE", "true")
    # See _effective_user_id in routes/onboarding.py — DEMO_MODE coerces
    # the owner_id, so the planted session must use that owner.
    state_machine.get_or_create("cust-1", "user-demo")
    with TestClient(app) as client:
        r1 = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "broker_timeout"},
        )
        r2 = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "compliance_hold"},
        )
    assert r1.status_code == 200
    assert r2.status_code == 200
    # submission_id stays the same (idempotent), but the mode flipped.
    assert r1.json()["submissionId"] == r2.json()["submissionId"]
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.demo_failure_mode is not None
    assert record.demo_failure_mode.value == "compliance_hold"


def test_submit_resubmit_without_failure_mode_preserves_existing(
    mock_jwt_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # body.demo_failure_mode is None → set_demo_failure_mode is never
    # called → the existing setting survives. Pins the
    # "if body.demo_failure_mode is not None" gate in the route — a
    # future refactor that always calls set_demo_failure_mode would
    # silently clear the prior mode.
    monkeypatch.setenv("DEMO_MODE", "true")
    # DEMO_MODE coerces owner_id to "user-demo" (see _effective_user_id).
    state_machine.get_or_create("cust-1", "user-demo")
    with TestClient(app) as client:
        client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "activation_failure"},
        )
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1"},
        )
    assert r.status_code == 200
    record = state_machine._SESSION_STORE["cust-1"]
    assert record.demo_failure_mode is not None
    assert record.demo_failure_mode.value == "activation_failure"


def test_submit_rejects_unknown_demo_failure_mode(mock_jwt_headers: dict[str, str]) -> None:
    # Pydantic validation catches anything outside the enum.
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "nuke_everything"},
        )
    assert r.status_code == 422


def test_submit_rejects_oversized_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "c" * 65},
        )
    assert r.status_code == 422


def test_submit_rejects_empty_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    # min_length=1 keeps an empty string from creating an unkeyable record.
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": ""},
        )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# /onboarding/submit — invite-email send (PoC ONLY)
# ---------------------------------------------------------------------------


def test_submit_with_deliverable_email_calls_helper(
    monkeypatch: pytest.MonkeyPatch,
    mock_jwt_headers: dict[str, str],
) -> None:
    # WEB_APP_URL is read at call time, so override it here to assert the
    # exact link_url shape the helper receives.
    monkeypatch.setenv("WEB_APP_URL", "https://demo.onboard.test")
    state_machine.get_or_create("cust-1", "user-qa")
    captured: dict[str, object] = {}

    def fake_send(**kwargs: object) -> str:
        captured.update(kwargs)
        return "sent"

    with patch("app.routes.onboarding.send_invite_email", side_effect=fake_send):
        with TestClient(app) as client:
            r = client.post(
                "/onboarding/submit",
                headers=mock_jwt_headers,
                json={
                    "customerId": "cust-1",
                    "recipientEmail": _TEST_INVITE_RECIPIENT,
                    "emailSubject": "Welcome to McKesson",
                    "emailBody": "Body of the message",
                },
            )

    assert r.status_code == 200, r.text
    assert r.json()["emailSendStatus"] == "sent"
    assert captured == {
        "recipient": _TEST_INVITE_RECIPIENT,
        "subject": "Welcome to McKesson",
        "body": "Body of the message",
        "link_url": "https://demo.onboard.test/onboarding/welcome?customerId=cust-1",
    }


def test_submit_without_email_fields_status_skipped(
    mock_jwt_headers: dict[str, str],
) -> None:
    state_machine.get_or_create("cust-1", "user-qa")
    with patch("app.routes.onboarding.send_invite_email") as mock_send:
        with TestClient(app) as client:
            r = client.post(
                "/onboarding/submit",
                headers=mock_jwt_headers,
                json={"customerId": "cust-1"},
            )

    assert r.status_code == 200, r.text
    assert r.json()["emailSendStatus"] == "skipped"
    mock_send.assert_not_called()


def test_submit_with_non_deliverable_recipient_status_skipped(
    mock_jwt_headers: dict[str, str],
) -> None:
    # End-to-end with the real helper — confirms the seeded .example
    # address never reaches a (hypothetical) ACS call. No SDK is
    # configured in tests, so this also doubles as proof that the
    # non-deliverable filter short-circuits before any ACS dependency
    # is touched.
    state_machine.get_or_create("cust-1", "user-qa")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={
                "customerId": "cust-1",
                "recipientEmail": "dr.patel@patelretina.example",
                "emailSubject": "Welcome",
                "emailBody": "Body",
            },
        )

    assert r.status_code == 200, r.text
    assert r.json()["emailSendStatus"] == "skipped_non_deliverable"


def test_submit_helper_failure_does_not_break_submit(
    mock_jwt_headers: dict[str, str],
) -> None:
    state_machine.get_or_create("cust-1", "user-qa")
    with patch("app.routes.onboarding.send_invite_email", return_value="failed"):
        with TestClient(app) as client:
            r = client.post(
                "/onboarding/submit",
                headers=mock_jwt_headers,
                json={
                    "customerId": "cust-1",
                    "recipientEmail": _TEST_INVITE_RECIPIENT,
                    "emailSubject": "Welcome",
                    "emailBody": "Body",
                },
            )

    # Submit still 200, state machine still advanced, submission minted.
    # Email failure is non-blocking by design.
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["submissionId"].startswith("sub-")
    assert payload["emailSendStatus"] == "failed"


@pytest.mark.parametrize(
    "missing_field",
    ["recipientEmail", "emailSubject", "emailBody"],
)
def test_submit_skips_email_when_any_field_missing(
    missing_field: str,
    mock_jwt_headers: dict[str, str],
) -> None:
    # Contract is all-or-nothing on the three email fields. If any one
    # is absent the route must skip the ACS call and return "skipped"
    # — never silently send a partial message.
    state_machine.get_or_create("cust-1", "user-qa")
    payload: dict[str, object] = {
        "customerId": "cust-1",
        "recipientEmail": _TEST_INVITE_RECIPIENT,
        "emailSubject": "Welcome",
        "emailBody": "Body",
    }
    del payload[missing_field]

    with patch("app.routes.onboarding.send_invite_email") as mock_send:
        with TestClient(app) as client:
            r = client.post("/onboarding/submit", headers=mock_jwt_headers, json=payload)

    assert r.status_code == 200, r.text
    assert r.json()["emailSendStatus"] == "skipped"
    mock_send.assert_not_called()


def test_submit_falls_back_to_default_web_app_url_when_env_malformed(
    monkeypatch: pytest.MonkeyPatch,
    mock_jwt_headers: dict[str, str],
) -> None:
    # WEB_APP_URL with a non-http(s) scheme must be replaced with the
    # default before being spliced into the email body. Guards against
    # a misconfigured or compromised env var producing javascript: /
    # attacker-domain links in outbound mail.
    monkeypatch.setenv("WEB_APP_URL", "javascript:alert(1)//")
    state_machine.get_or_create("cust-1", "user-qa")
    captured: dict[str, object] = {}

    def fake_send(**kwargs: object) -> str:
        captured.update(kwargs)
        return "sent"

    with patch("app.routes.onboarding.send_invite_email", side_effect=fake_send):
        with TestClient(app) as client:
            r = client.post(
                "/onboarding/submit",
                headers=mock_jwt_headers,
                json={
                    "customerId": "cust-1",
                    "recipientEmail": _TEST_INVITE_RECIPIENT,
                    "emailSubject": "Welcome",
                    "emailBody": "Body",
                },
            )

    assert r.status_code == 200, r.text
    link = str(captured["link_url"])
    assert link.startswith("http://localhost:5173/onboarding/welcome"), link
    assert "javascript:" not in link


def test_submit_does_not_resend_email_on_idempotent_resubmit(
    mock_jwt_headers: dict[str, str],
) -> None:
    # First submit fires ACS exactly once; a second /submit on the same
    # session (network blip, double-click, retry) must NOT fire ACS again
    # — both for ACS billing and to avoid duplicate customer emails.
    state_machine.get_or_create("cust-1", "user-qa")
    payload = {
        "customerId": "cust-1",
        "recipientEmail": _TEST_INVITE_RECIPIENT,
        "emailSubject": "Welcome",
        "emailBody": "Body",
    }
    with patch("app.routes.onboarding.send_invite_email", return_value="sent") as mock_send:
        with TestClient(app) as client:
            r1 = client.post("/onboarding/submit", headers=mock_jwt_headers, json=payload)
            r2 = client.post("/onboarding/submit", headers=mock_jwt_headers, json=payload)

    assert r1.status_code == 200
    assert r2.status_code == 200
    # Both calls succeed and return the same submission_id (existing idempotency).
    assert r1.json()["submissionId"] == r2.json()["submissionId"]
    # First call sends, second call skips.
    assert r1.json()["emailSendStatus"] == "sent"
    assert r2.json()["emailSendStatus"] == "skipped"
    mock_send.assert_called_once()


def test_submit_url_encodes_customer_id_in_link(
    monkeypatch: pytest.MonkeyPatch,
    mock_jwt_headers: dict[str, str],
) -> None:
    # Defensive: if a customer_id ever contains a URL-special char (e.g.
    # a space or '+'), the link in the email must encode it correctly.
    # Today the seed ids are safe, but the route now uses urlencode so
    # this guards against a future seed change leaking a broken link.
    monkeypatch.setenv("WEB_APP_URL", "https://demo.onboard.test")
    state_machine.get_or_create("cust patel+1", "user-qa")
    captured: dict[str, object] = {}

    def fake_send(**kwargs: object) -> str:
        captured.update(kwargs)
        return "sent"

    with patch("app.routes.onboarding.send_invite_email", side_effect=fake_send):
        with TestClient(app) as client:
            r = client.post(
                "/onboarding/submit",
                headers=mock_jwt_headers,
                json={
                    "customerId": "cust patel+1",
                    "recipientEmail": _TEST_INVITE_RECIPIENT,
                    "emailSubject": "Welcome",
                    "emailBody": "Body",
                },
            )

    assert r.status_code == 200, r.text
    assert (
        captured["link_url"]
        == "https://demo.onboard.test/onboarding/welcome?customerId=cust+patel%2B1"
    )


# ---------------------------------------------------------------------------
# /onboarding/{id}/status
# ---------------------------------------------------------------------------


def _seed_submitted(customer_id: str = "cust-1", user_id: str = "user-qa") -> str:
    """Create a session and walk it to submitted, return the submission_id."""
    from app.workflow.state_machine import OnboardingStep

    state_machine.get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        state_machine.advance(customer_id, user_id, OnboardingStep(step))
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


def test_status_returns_timeline_for_submitted_session(
    mock_jwt_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["submissionId"] == submission_id
    assert payload["customerId"] == "cust-1"
    # 5 stages always returned regardless of timeline position.
    assert len(payload["stages"]) == 5
    assert {s["id"] for s in payload["stages"]} == {
        "queued",
        "broker_checks",
        "compliance_review",
        "account_provisioning",
        "activated",
    }


def test_status_at_t0_shows_queued_in_progress(mock_jwt_headers: dict[str, str]) -> None:
    # Polling immediately after submit: queued is the only in_progress
    # stage; everything downstream is pending.
    submission_id = _seed_submitted()
    state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC)
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["currentStage"] == "queued"
    by_id = {s["id"]: s for s in payload["stages"]}
    assert by_id["queued"]["status"] == "in_progress"
    for stage in ("broker_checks", "compliance_review", "account_provisioning", "activated"):
        assert by_id[stage]["status"] == "pending"
    assert payload["completedAt"] is None


def test_status_progresses_when_submitted_at_is_backdated(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Backdate submitted_at to drive the timeline forward without
    # sleeping. /status reads the record's submitted_at and uses
    # wall-clock now, so a 30s-old submission shows fully complete
    # (past the 25s end_at of the final stage).
    submission_id = _seed_submitted()
    state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(seconds=30)
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["currentStage"] == "activated"
    assert payload["completedAt"] is not None
    # All five stages must report complete — pinning the full set so a
    # regression that leaves one stage stuck (e.g. the terminal
    # `activated` milestone) doesn't slip past the currentStage check.
    for stage_item in payload["stages"]:
        assert stage_item["status"] == "complete", f"{stage_item['id']} not complete"


def test_status_surfaces_demo_failure_mode_when_set(
    mock_jwt_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Submit with demo failure, then backdate so the failure window has
    # been crossed (broker_checks fails at t>=10s).
    monkeypatch.setenv("DEMO_MODE", "true")
    # DEMO_MODE coerces owner_id to "user-demo" (see _effective_user_id).
    state_machine.get_or_create("cust-1", "user-demo")
    with TestClient(app) as client:
        submit_r = client.post(
            "/onboarding/submit",
            headers=mock_jwt_headers,
            json={"customerId": "cust-1", "demoFailureMode": "broker_timeout"},
        )
        assert submit_r.status_code == 200
        submission_id = submit_r.json()["submissionId"]
        state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(
            seconds=12
        )
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["demoFailureMode"] == "broker_timeout"
    assert payload["currentStage"] == "broker_checks"
    by_id = {s["id"]: s for s in payload["stages"]}
    assert by_id["broker_checks"]["status"] == "failed"
    assert by_id["broker_checks"]["failureReason"] is not None
    assert by_id["compliance_review"]["status"] == "blocked"


def test_status_surfaces_activation_failure_at_provisioning_stage(
    mock_jwt_headers: dict[str, str],
) -> None:
    # activation_failure surfaces at t>=25s (account_provisioning's end_at).
    # The pinned-failure pre-end_at behavior is in test_activation; this
    # test exercises the route surface for the third failure mode (the
    # broker_timeout case is covered in the test above; this completes
    # the trio).
    from shared_api.schemas import DemoFailureMode

    submission_id = _seed_submitted()
    state_machine._SESSION_STORE["cust-1"].demo_failure_mode = DemoFailureMode.activation_failure
    state_machine._SESSION_STORE["cust-1"].submitted_at = datetime.now(UTC) - timedelta(seconds=30)
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_jwt_headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["currentStage"] == "account_provisioning"
    by_id = {s["id"]: s for s in payload["stages"]}
    assert by_id["account_provisioning"]["status"] == "failed"
    assert by_id["account_provisioning"]["failureReason"] is not None
    assert by_id["activated"]["status"] == "blocked"
    # Timeline broke — completedAt must NOT be set even though wall-clock
    # elapsed has passed the natural completion window.
    assert payload["completedAt"] is None


def test_status_returns_404_for_unknown_submission_id(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        r = client.get("/onboarding/sub-nope/status", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_status_rejects_oversized_submission_id(mock_jwt_headers: dict[str, str]) -> None:
    # Path constraint max_length=64 rejects the URL before the handler runs.
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{'s' * 65}/status", headers=mock_jwt_headers)
    assert r.status_code == 422


def test_status_accepts_64_char_submission_id_then_404s(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Exactly 64 chars satisfies the Path constraint, so the request
    # reaches the handler — which then 404s on the unknown id. Pins both
    # the at-cap acceptance and that the route is correctly wired.
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{'s' * 64}/status", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_status_returns_404_for_cross_user_submission(
    mock_other_user_headers: dict[str, str],
) -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_other_user_headers)
    assert r.status_code == 404


def test_status_requires_auth() -> None:
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status")
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# DEMO_MODE auth relaxation — /save, /submit, /status under is_demo_mode()
# ---------------------------------------------------------------------------


def test_status_csr_scope_under_demo_mode(
    mock_other_user_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Seed a submission as user-qa, then GET /status as user-qa-other
    # with DEMO_MODE on — route drops the ownership check so the second
    # user sees the timeline instead of 404. Outside DEMO_MODE the
    # cross-user-404 contract still applies (covered separately above).
    monkeypatch.setenv("DEMO_MODE", "true")
    submission_id = _seed_submitted()
    with TestClient(app) as client:
        r = client.get(f"/onboarding/{submission_id}/status", headers=mock_other_user_headers)
    assert r.status_code == 200
    assert r.json()["submissionId"] == submission_id


def test_save_demo_mode_coerces_user_id(
    mock_jwt_headers: dict[str, str],
    mock_other_user_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two distinct mock JWTs (sub=user-qa, sub=user-qa-other) both /save
    # against the same customerId under DEMO_MODE. Coercion to
    # "user-demo" means both calls land on the same underlying session
    # — assert via _SESSION_STORE that exactly one record exists and
    # its user_id is the coerced value.
    monkeypatch.setenv("DEMO_MODE", "true")
    body = {"customerId": "cust-shared", "step": "intake", "data": {"legal_name": "X"}}
    with TestClient(app) as client:
        r1 = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
        r2 = client.post("/onboarding/save", headers=mock_other_user_headers, json=body)
    assert r1.status_code == 200
    assert r2.status_code == 200
    record = state_machine._SESSION_STORE["cust-shared"]
    assert record.user_id == "user-demo"


def test_save_user_scoped_outside_demo_mode(
    mock_jwt_headers: dict[str, str], mock_other_user_headers: dict[str, str]
) -> None:
    # Pin the unchanged contract: with DEMO_MODE off (autouse delenv),
    # the second user gets a 404 because the first user's session is
    # cross-user. No coercion fires.
    body = {"customerId": "cust-scoped", "step": "intake", "data": {}}
    with TestClient(app) as client:
        r1 = client.post("/onboarding/save", headers=mock_jwt_headers, json=body)
        assert r1.status_code == 200
        r2 = client.post("/onboarding/save", headers=mock_other_user_headers, json=body)
    assert r2.status_code == 404


def test_save_logs_real_user_id_under_demo_mode(
    mock_jwt_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Regression guard: coercion targets state-machine ownership only.
    # The structured `onboarding_save` log line must continue to carry
    # the real user_id from the JWT so audit traces are accurate.
    import logging

    monkeypatch.setenv("DEMO_MODE", "true")
    caplog.set_level(logging.INFO, logger="app.routes.onboarding")
    with TestClient(app) as client:
        r = client.post(
            "/onboarding/save",
            headers=mock_jwt_headers,
            json={"customerId": "cust-log", "step": "intake", "data": {}},
        )
    assert r.status_code == 200
    save_records = [rec for rec in caplog.records if "onboarding_save" in rec.getMessage()]
    assert save_records, "expected onboarding_save log line"
    assert any("user-qa" in rec.getMessage() for rec in save_records)
    assert all("user-demo" not in rec.getMessage() for rec in save_records)
