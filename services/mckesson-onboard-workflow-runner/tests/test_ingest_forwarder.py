"""How the runner's answer is read: which statuses are about the message and which are not."""

from __future__ import annotations

import pytest

from app.ingest.forwarder import Verdict, _read

D, P, C, U = Verdict.DELIVERED, Verdict.PERMANENT, Verdict.RETRY_CONFLICT, Verdict.RETRY_UNAVAILABLE


@pytest.mark.parametrize(
    ("status", "code", "verdict"),
    [
        (202, None, D),
        (200, None, D),
        (400, "bad_request", P),
        (413, "payload_too_large", P),
        (422, "unknown_event_type", P),
        (409, "no_workflow", C),
        (404, "onboarding_not_found", C),
        (404, None, U),
        (404, "something_else", U),
        (401, "unauthorized", U),
        (403, "service_not_allowed", U),
        (405, None, U),
        (408, None, U),
        (415, None, U),
        (429, None, U),
        (301, None, U),
        (302, None, U),
        (500, None, U),
        (502, None, U),
        (503, None, U),
    ],
)
def test_each_status_has_one_verdict(status: int, code: str | None, verdict: Verdict) -> None:
    assert _read(status, code).verdict is verdict


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"error": {"code": "unknown_event_type"}}, "unknown_event_type"),
        ({"error": {"code": "<html>proxy error page</html>"}}, None),
        ({"error": {"code": "x" * 65}}, None),
        ({"error": {"code": "Has Spaces"}}, None),
        ({"error": {"code": 42}}, None),
    ],
)
def test_only_a_short_token_is_taken_as_the_runners_error_code(
    body: dict[str, object], expected: str | None
) -> None:
    """The code reaches a log line and a dead-letter header: free text from a proxy must not."""
    import httpx

    from app.ingest.forwarder import _error_code

    assert _error_code(httpx.Response(422, json=body)) == expected


def test_an_ignored_event_is_delivered_not_retried() -> None:
    """The runner answers 202 ``ignored`` for an existing customer: the message is done."""
    assert _read(202, None).verdict is D


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"status": "ignored", "reason": "existing_customer"}, "existing_customer"),
        ({"status": "accepted"}, None),
        ({"status": "ignored", "reason": "<html>"}, None),
        ({"status": "ignored", "reason": 7}, None),
    ],
)
def test_the_ignored_reason_is_read_only_as_a_short_token(
    body: dict[str, object], expected: str | None
) -> None:
    import httpx

    from app.ingest.forwarder import _ignored_reason

    assert _ignored_reason(httpx.Response(202, json=body)) == expected


async def test_a_200_duplicate_is_delivered_and_marked_so_it_can_be_logged() -> None:
    import httpx

    from app.ingest.contract import SourceMessage
    from app.ingest.forwarder import Forwarder
    from app.ingest.mapper import map_message
    from testing.ingest_helpers import start_message

    event = map_message(SourceMessage.model_validate(start_message()))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "duplicate"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://runner"
    ) as client:
        outcome = await Forwarder(client, "k" * 40).forward(event)
    assert outcome.verdict is Verdict.DELIVERED and outcome.duplicate
