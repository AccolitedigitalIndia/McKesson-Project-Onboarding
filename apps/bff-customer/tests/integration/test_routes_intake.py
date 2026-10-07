"""POST /intake/classify — deterministic happy path + LLM fallback seams.

Claude is mocked at the `app.workflows.runtime.call_claude` seam (matching
test_workflow_runtime.py) so no network traffic leaves the test process
and every fallback branch is exercised deterministically.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import anthropic
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from app.main import app
from app.routes.intake import _LLM_SENSITIVE_FIELDS, _sanitize_for_llm
from fastapi.testclient import TestClient
from shared_api.schemas import ClassifyRequest

_PATEL_BODY = {
    "dea": "AB1234567",
    "npi": "1234567890",
    "stateLicenseNumber": "PH-12345",
    "legalName": "Patel Retina Specialists, LLC",
}

_AMBIGUOUS_BODY = {
    "legalName": "Regional Medical Group",
    "taxId": "12-3456789",
}


def _mock_message_with_tool(name: str, tool_input: dict[str, object]) -> Message:
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-5-20250929",
        content=[ToolUseBlock(type="tool_use", id="toolu_test", name=name, input=tool_input)],
        stop_reason="tool_use",
        stop_sequence=None,
        usage=Usage(input_tokens=200, output_tokens=40),
    )


def _mock_message_text_only(text: str) -> Message:
    return Message(
        id="msg_test",
        type="message",
        role="assistant",
        model="claude-sonnet-4-5-20250929",
        content=[TextBlock(type="text", text=text)],
        stop_reason="end_turn",
        stop_sequence=None,
        usage=Usage(input_tokens=200, output_tokens=20),
    )


@patch("app.workflows.runtime.call_claude")
def test_deterministic_path_skips_llm(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Patel-shaped request should resolve deterministically with high
    # confidence. The mock exists to catch any accidental call — assert
    # zero invocations, not just "didn't crash".
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_PATEL_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["archetype"] == "independent_pharmacy"
    assert body["confidence"] == "high"
    mock_call.assert_not_called()


@patch("app.workflows.runtime.call_claude")
def test_llm_commit_archetype_maps_to_response(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    mock_call.return_value = _mock_message_with_tool(
        "commit_archetype",
        {
            "archetype": "healthcare_network",
            "confidence": "medium",
            "reasoning": "Legal name suggests a network; tax id consistent with IDN pattern.",
        },
    )
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["archetype"] == "healthcare_network"
    assert body["confidence"] == "medium"
    assert "network" in body["reasoning"].lower()
    mock_call.assert_called_once()


@patch("app.workflows.runtime.call_claude")
def test_llm_request_clarification_maps_to_needs_clarification(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    mock_call.return_value = _mock_message_with_tool(
        "request_clarification",
        {
            "field": "archetype",
            "question": "Do you operate a single pharmacy or a multi-site network?",
            "candidate_values": ["independent_pharmacy", "healthcare_network"],
        },
    )
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["archetype"] is None
    assert body["confidence"] == "needs_clarification"
    assert body["clarifyingQuestion"].startswith("Do you")
    assert set(body["candidates"]) == {"independent_pharmacy", "healthcare_network"}


@patch("app.workflows.runtime.call_claude")
def test_llm_api_error_degrades_to_low_confidence(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Simulate a transient Claude outage. Contract: 200 with confidence=low
    # and a reasoning note, not a 5xx — the demo shouldn't break on a
    # flaky API call.
    mock_call.side_effect = anthropic.APIConnectionError(request=MagicMock())
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["confidence"] == "low"
    assert "fallback" in body["reasoning"].lower()


@patch("app.workflows.runtime.call_claude")
def test_llm_text_only_response_degrades_to_low_confidence(
    mock_call: MagicMock, mock_jwt_headers: dict[str, str]
) -> None:
    # Claude occasionally ignores the tool-only instruction and answers in
    # free text. Same contract as an API error — fall back to deterministic
    # with confidence=low.
    mock_call.return_value = _mock_message_text_only("I think it's a pharmacy?")
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_AMBIGUOUS_BODY, headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["confidence"] == "low"


def test_intake_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=_PATEL_BODY)
    assert r.status_code == 401


def test_intake_rejects_oversized_free_text(mock_jwt_headers: dict[str, str]) -> None:
    # Field-level max_length on ClassifyRequest guards the LLM surface.
    body = {"freeTextDescription": "x" * 2001}
    with TestClient(app) as client:
        r = client.post("/intake/classify", json=body, headers=mock_jwt_headers)
    assert r.status_code == 422


# --- _sanitize_for_llm unit tests -------------------------------------------
# Direct coverage for the function; the route tests only prove the sanitizer
# is wired into the LLM path, not that the payload shape is exactly what the
# workflow prompt promises Claude will see.


def test_sanitize_drops_all_regulatory_identifier_values() -> None:
    # Every field in _LLM_SENSITIVE_FIELDS must be absent as a raw key in the
    # output — no EIN, DEA, NPI, GLN, HIN, or state license value leaves the
    # process, only a flag that the field was present. email/contact_email
    # are also in _LLM_SENSITIVE_FIELDS as defensive entries (not currently
    # carried on ClassifyRequest); when they get added, the sanitizer
    # already covers them.
    body = ClassifyRequest(
        legal_name="Patel Retina Specialists",
        tax_id="12-3456789",
        dea="AB1234567",
        npi="1234567890",
        gln="1234567890123",
        hin="123456789",
        state_license_number="PH-12345",
    )
    out = _sanitize_for_llm(body)
    for sensitive in _LLM_SENSITIVE_FIELDS:
        assert sensitive not in out, f"{sensitive!r} value leaked into LLM payload"
    populated_on_request = _LLM_SENSITIVE_FIELDS & set(body.model_dump(exclude_none=True))
    assert out["identifiers_present"] == sorted(populated_on_request)


def test_sanitize_passes_text_fields_verbatim() -> None:
    body = ClassifyRequest(
        legal_name="Acme Pharmacy",
        specialty="compounding",
        practice_type_hint="independent pharmacy",
        free_text_description="single-site, no affiliates",
    )
    out = _sanitize_for_llm(body)
    assert out["legal_name"] == "Acme Pharmacy"
    assert out["specialty"] == "compounding"
    assert out["practice_type_hint"] == "independent pharmacy"
    assert out["free_text_description"] == "single-site, no affiliates"
    assert out["identifiers_present"] == []


def test_sanitize_whitespace_only_identifiers_not_counted_as_present() -> None:
    # A stray whitespace-only value shouldn't manufacture a false positive in
    # identifiers_present — that would mislead Claude about which regulatory
    # identifiers the customer actually holds.
    body = ClassifyRequest(dea="   ", npi="1234567890")
    out = _sanitize_for_llm(body)
    assert out["identifiers_present"] == ["npi"]


def test_sanitize_empty_request_produces_only_presence_list() -> None:
    out = _sanitize_for_llm(ClassifyRequest())
    assert out == {"identifiers_present": []}
