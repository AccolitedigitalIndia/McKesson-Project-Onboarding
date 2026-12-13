"""The invitation service's recovery-state answer: parsed, or a GatewayError (never a bare 500)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from app.signin import recovery_state_client
from app.signin.config import SigninConfig
from app.signin.gateway import GatewayError
from app.signin.recovery_state_client import _parse, get_recovery_state


def _ok(body: object) -> httpx.Response:
    return httpx.Response(200, json=body)


def test_a_well_formed_answer_is_read() -> None:
    state = _parse(
        _ok({"status": "ACTIVE", "password_changed": "2026-12-07T08:00:00Z", "sub": "00uPATEL"}),
        1,
    )

    assert state.status == "ACTIVE"
    assert state.sub == "00uPATEL"
    assert state.password_changed == datetime(2026, 12, 7, 8, 0, tzinfo=UTC)


def test_a_timestamp_without_an_offset_is_taken_as_utc() -> None:
    state = _parse(
        _ok({"status": "ACTIVE", "password_changed": "2026-12-07T08:00:00", "sub": "00u"}), 1
    )

    assert state.password_changed is not None
    assert state.password_changed.tzinfo is not None
    # Comparable with an aware datetime (a naive one would raise TypeError here).
    assert state.password_changed <= datetime.now(UTC)


def test_no_password_change_yet_is_none() -> None:
    state = _parse(_ok({"status": "ACTIVE", "password_changed": None, "sub": "00u"}), 1)

    assert state.password_changed is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json at all"),
        _ok({"password_changed": None, "sub": "00u"}),  # no status
        _ok({"status": "ACTIVE", "password_changed": None}),  # no sub
        _ok({"status": "ACTIVE", "password_changed": "yesterday-ish", "sub": "00u"}),
        _ok(["a", "list"]),
        _ok(None),
    ],
    ids=["not_json", "no_status", "no_sub", "bad_timestamp", "a_list", "null"],
)
def test_a_malformed_answer_is_a_gateway_error(response: httpx.Response) -> None:
    with pytest.raises(GatewayError):
        _parse(response, 1)


# --- get_recovery_state: what the invitation service answers --------------------------------------

_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _config(*, configured: bool = True) -> SigninConfig:
    return SigninConfig(
        invitation_service_url="http://invitations.test" if configured else "",
        invitation_service_api_key="key" if configured else "",
    )


def _serve(monkeypatch: pytest.MonkeyPatch, handler) -> list[httpx.Request]:  # type: ignore[no-untyped-def]
    """Route the client's calls to `handler` instead of the network."""
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        recovery_state_client.httpx,
        "AsyncClient",
        lambda **kw: _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(respond), **kw),
    )
    return seen


async def test_a_404_means_okta_has_no_such_user(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, lambda r: httpx.Response(404, json={"detail": "No such user"}))

    assert await get_recovery_state(_config(), "a@example.com") is None


async def test_a_found_user_is_read_and_the_call_carries_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _serve(
        monkeypatch,
        lambda r: httpx.Response(
            200, json={"status": "ACTIVE", "password_changed": None, "sub": "00u1"}
        ),
    )

    state = await get_recovery_state(_config(), "a@example.com")

    assert state is not None and state.sub == "00u1"
    assert seen[0].url.path == "/invitationService/recovery-state"
    assert seen[0].headers["X-API-Key"] == "key"


@pytest.mark.parametrize("status_code", [500, 502, 503])
async def test_a_server_error_is_an_http_error_the_caller_can_retry(
    monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    _serve(monkeypatch, lambda r: httpx.Response(status_code))

    with pytest.raises(httpx.HTTPStatusError):
        await get_recovery_state(_config(), "a@example.com")


async def test_an_unreachable_service_is_an_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _serve(monkeypatch, refuse)

    with pytest.raises(httpx.ConnectError):
        await get_recovery_state(_config(), "a@example.com")


async def test_a_service_that_is_not_configured_is_a_gateway_error() -> None:
    with pytest.raises(GatewayError):
        await get_recovery_state(_config(configured=False), "a@example.com")
