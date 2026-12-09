"""The factor-reset call to the invitation-service (MPL344-D1): what each answer means."""

from __future__ import annotations

import json

import httpx
import pytest
from app.okta_events import factor_reset

_RealAsyncClient = httpx.AsyncClient


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    monkeypatch.setenv("INVITATION_SERVICE_URL", "http://invitation.test")
    monkeypatch.setenv("INVITATION_SERVICE_API_KEY", "key-for-tests")
    return []


def answer(
    monkeypatch: pytest.MonkeyPatch, seen: list[httpx.Request], response: httpx.Response
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    monkeypatch.setattr(
        factor_reset.httpx,
        "AsyncClient",
        lambda **kw: _RealAsyncClient(transport=httpx.MockTransport(handle), **kw),
    )


async def test_a_reset_posts_the_okta_id_with_the_key(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch, configured, httpx.Response(204))

    assert await factor_reset.reset_factors("00uX", event_id="e1") is True
    [request] = configured
    assert str(request.url) == "http://invitation.test/invitationService/reset-factors"
    assert request.headers["X-API-Key"] == "key-for-tests"
    assert json.loads(request.content) == {"okta_user_id": "00uX"}


async def test_an_okta_account_that_is_gone_has_nothing_to_reset(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch, configured, httpx.Response(404, json={}))

    assert await factor_reset.reset_factors("00uX", event_id="e1") is True


@pytest.mark.parametrize("status_code", [401, 422])
async def test_an_answer_a_retry_cannot_change_is_skipped(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    answer(monkeypatch, configured, httpx.Response(status_code, json={}))

    assert await factor_reset.reset_factors("00uX", event_id="e1") is False


@pytest.mark.parametrize("status_code", [500, 502, 503, 408, 429])
async def test_an_answer_a_retry_can_change_raises(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    answer(monkeypatch, configured, httpx.Response(status_code, json={}))

    with pytest.raises(factor_reset.FactorResetError):
        await factor_reset.reset_factors("00uX", event_id="e1")


def _okta_failure(status_code: int, code: str, retryable: bool) -> httpx.Response:
    detail = {"code": code, "message": "m", "retryable": retryable, "reference": "r"}
    return httpx.Response(status_code, json={"detail": detail})


async def test_a_502_the_service_calls_not_retryable_is_skipped(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    """okta_misconfigured is a 502, but redelivery cannot cure it: no retry loop."""
    answer(monkeypatch, configured, _okta_failure(502, "okta_misconfigured", False))

    assert await factor_reset.reset_factors("00uX", event_id="e1") is False


async def test_a_502_the_service_calls_retryable_raises(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch, configured, _okta_failure(502, "okta_unavailable", True))

    with pytest.raises(factor_reset.FactorResetError):
        await factor_reset.reset_factors("00uX", event_id="e1")


async def test_a_503_rate_limit_the_service_calls_retryable_raises(
    configured: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch, configured, _okta_failure(503, "okta_rate_limited", True))

    with pytest.raises(factor_reset.FactorResetError):
        await factor_reset.reset_factors("00uX", event_id="e1")


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(502, content=b"<html>bad gateway</html>"), True),  # not JSON
        (httpx.Response(502, json=["a"]), True),  # a list
        (httpx.Response(500, json={"detail": "boom"}), True),  # FastAPI's plain string
        (httpx.Response(401, json={"detail": "no"}), False),
        (httpx.Response(502, json={"detail": {"retryable": "false"}}), True),  # not a bool
        (httpx.Response(429, json={"detail": {}}), True),
        (httpx.Response(502, json={"detail": {"retryable": False}}), False),
        (httpx.Response(400, json={"detail": {"retryable": True}}), True),
    ],
)
def test_is_retryable_reads_the_flag_or_falls_back_to_the_status(
    response: httpx.Response, expected: bool
) -> None:
    assert factor_reset._is_retryable(response) is expected


async def test_without_the_invitation_service_nothing_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INVITATION_SERVICE_URL", "")
    monkeypatch.setenv("INVITATION_SERVICE_API_KEY", "")

    assert await factor_reset.reset_factors("00uX", event_id="e1") is False
