"""The invitation service's recovery-state answer: parsed, or a GatewayError (never a bare 500)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from app.signin.gateway import GatewayError
from app.signin.recovery_state_client import _parse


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
