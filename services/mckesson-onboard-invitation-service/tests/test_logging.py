"""ADR-0005: the invitation flow emits its business events, and no log line carries PII."""

from __future__ import annotations

import io
import logging
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from mckesson_logging import clear_request_context
from testing.helpers import SettingsFactory, flatten_log_line, parse_log_lines

EMAIL = "dr.patel@example.com"
TENANT = "00000000-0000-0000-0000-000000000002"


def _user(status: str = "invited") -> dict[str, Any]:
    return {
        "uid": str(uuid.uuid4()),
        "user_type": "external",
        "tenant_uids": [TENANT],
        "email": EMAIL,
        "display_name": "Dr Patel",
        "status": status,
        "created_at": "2026-11-20T10:00:00Z",
    }


def _user_service(create: httpx.Response | None = None) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/users":
            return httpx.Response(200, json={"items": [], "total": 0})
        if request.method == "POST" and request.url.path == "/users":
            return create or httpx.Response(201, json=_user())
        if request.method == "PATCH" and request.url.path.endswith("/okta"):
            return httpx.Response(200, json=_user())
        return httpx.Response(404, json={"code": "not_found"})

    return httpx.MockTransport(handle)


def _okta() -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lifecycle/activate"):
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    return httpx.MockTransport(handle)


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_request_context()
    yield
    clear_request_context()


def _lines(buffer: io.StringIO) -> list[dict[str, Any]]:
    return parse_log_lines(buffer)


def _invite(
    make_settings: SettingsFactory, create: httpx.Response | None = None
) -> tuple[Any, list[dict[str, Any]], str]:
    app = create_app(
        make_settings(log_format="json"),
        okta_transport=_okta(),
        user_service_transport=_user_service(create),
    )
    buffer = io.StringIO()
    with TestClient(app) as client:  # the lifespan configures logging, so attach after it
        root = logging.getLogger()
        handler = logging.StreamHandler(buffer)
        handler.setFormatter(root.handlers[0].formatter)
        root.addHandler(handler)
        try:
            response = client.post(
                "/invitationService", json={"email": EMAIL, "tenant_uid": TENANT}
            )
        finally:
            root.removeHandler(handler)
    return response, _lines(buffer), buffer.getvalue()


def test_invitation_emits_its_business_events(make_settings: SettingsFactory) -> None:
    response, lines, _ = _invite(make_settings)

    assert response.status_code == 202
    events = [x["event"] for x in lines]
    assert "invited_user_recorded" in events
    assert "user_service_call_completed" in events
    sent = next(x for x in lines if x["event"] == "invitation_sent")
    # The response says nothing about the person; the log has the id.
    assert response.json() == {"status": "accepted"}
    assert (
        sent["user_uid"]
        == next(x for x in lines if x["event"] == "invited_user_recorded")["user_uid"]
    )
    assert sent["action"] == "created"
    assert isinstance(sent["duration_ms"], float)
    calls = [x for x in lines if x["event"] == "user_service_call_completed"]
    assert {c["method"] for c in calls} == {"GET", "POST", "PATCH"}
    assert all("duration_ms" in c for c in calls)
    # The Okta details are written back to the user: once staged, once provisioned.
    assert [c["method"] for c in calls].count("PATCH") == 2


def test_the_story_of_one_invitation_is_in_the_log_with_ids_only(
    make_settings: SettingsFactory,
) -> None:
    response, lines, raw = _invite(make_settings)

    by_event = {x["event"]: x for x in lines}
    uid = by_event["invited_user_recorded"]["user_uid"]
    # What the user-service lookup found (nobody yet), without saying who it looked for.
    assert by_event["user_lookup_completed"]["found"] is False
    # The Okta side, by id: the user was staged, then activation (the email) was requested.
    assert by_event["okta_user_staged"]["okta_user_id"] == "00u1"
    assert by_event["okta_activation_requested"]["okta_user_id"] == "00u1"
    assert by_event["okta_activation_requested"]["action"] == "activate"
    sent = by_event["invitation_sent"]
    assert (sent["user_uid"], sent["okta_user_id"], sent["tenant_uids"]) == (uid, "00u1", [TENANT])
    # Every one of those lines belongs to the same request.
    story = (
        "user_lookup_completed",
        "invited_user_recorded",
        "okta_user_staged",
        "okta_activation_requested",
        "invitation_sent",
    )
    assert len({by_event[e]["request_id"] for e in story}) == 1
    assert EMAIL not in raw


def test_every_response_carries_a_request_id_and_log_lines_share_it(
    make_settings: SettingsFactory,
) -> None:
    response, lines, _ = _invite(make_settings)

    request_id = response.headers["x-request-id"]
    assert request_id
    completed = next(x for x in lines if x["event"] == "request_completed")
    assert completed["request_id"] == request_id
    assert completed["status_code"] == 202


def test_no_log_line_contains_the_invitee_email(make_settings: SettingsFactory) -> None:
    _, _, raw = _invite(make_settings)

    assert raw
    assert EMAIL not in raw
    assert "Dr Patel" not in raw


def test_a_rejected_tenant_is_logged_as_a_warning(make_settings: SettingsFactory) -> None:
    rejected = httpx.Response(422, json={"code": "tenant_mismatch"})

    response, lines, raw = _invite(make_settings, create=rejected)

    assert response.status_code == 422
    event = next(x for x in lines if x["event"] == "invitation_rejected")
    assert event["reason"] == "invalid_tenant"
    assert event["level"] == "warning"
    assert EMAIL not in raw


def test_the_flattened_line_does_not_promote_a_misplaced_envelope_field() -> None:
    line = flatten_log_line(
        {
            "event": "x",
            "attributes": {"category": "request", "queue": "a", "http": {"method": "GET"}},
        }
    )
    assert line["queue"] == "a" and line["method"] == "GET"
    assert "category" not in line  # an envelope field is read from the top level only
