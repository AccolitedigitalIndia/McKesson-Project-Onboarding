"""What counts as an outage of the user-service or the configurator-service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app import config_client
from app.config_client import ConfigUnavailable
from app.errors import (
    OUTAGE_GIVE_UP_SECONDS,
    ApiError,
    OutageNote,
    is_outage,
    next_outage_note,
    outage_delay,
    parse_outage_note,
)
from app.identity import IdentityUnavailable
from app.repository.parameters import whole_number


@pytest.mark.parametrize(
    "exc",
    [
        IdentityUnavailable("down"),
        ConfigUnavailable("down"),
        ApiError(503, "config_unavailable", "x"),
    ],
)
def test_an_unavailable_service_is_an_outage(exc: BaseException) -> None:
    assert is_outage(exc)


@pytest.mark.parametrize(
    "exc",
    [
        ApiError(409, "tenant_code_taken", "x"),  # the data is refused: not an outage
        ApiError(503, "permission_lookup_failed", "x"),
        ApiError(500, "identity_unavailable", "x"),
        RuntimeError("boom"),
    ],
)
def test_anything_else_is_not(exc: BaseException) -> None:
    assert not is_outage(exc)


class Session:
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(scalar_one_or_none=lambda: uuid.uuid4())


class Down:
    async def parameter(self, key: str, version: uuid.UUID | None) -> str | None:
        raise ConfigUnavailable("down")


async def test_the_parameter_reader_raises_an_outage_unless_told_to_fall_back() -> None:
    config_client.use(Down())  # type: ignore[arg-type]
    try:
        with pytest.raises(ConfigUnavailable):
            await whole_number(Session(), "inbox_max_attempts", uuid.uuid4(), 5)  # type: ignore[arg-type]
        got = await whole_number(
            Session(),  # type: ignore[arg-type]
            "inbox_max_attempts",
            uuid.uuid4(),
            5,
            default_when_unavailable=True,
        )
        assert got == 5
    finally:
        config_client.use(None)


# ---------------------------------------------------------------- the outage note in last_error
NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


def test_the_first_outage_of_a_row_that_waited_long_is_at_age_zero() -> None:
    """A scheduled action or a long-queued event has no note: its first blip is not out of time."""
    note, count, age = next_outage_note("IdentityUnavailable", None, NOW)
    assert (count, age) == (1, 0.0)
    assert note == "IdentityUnavailable (outage 1 since 2026-12-20T12:00:00Z)"
    assert parse_outage_note(note) == OutageNote(1, NOW)


def test_a_later_outage_keeps_the_time_of_the_first() -> None:
    first, _, _ = next_outage_note("IdentityUnavailable", None, NOW)
    later = NOW + timedelta(minutes=45)
    note, count, age = next_outage_note("ConfigUnavailable", first, later)
    assert count == 2 and age == 45 * 60
    assert note == "ConfigUnavailable (outage 2 since 2026-12-20T12:00:00Z)"


def test_after_an_hour_from_the_first_outage_the_age_reaches_the_give_up_time() -> None:
    first, _, _ = next_outage_note("IdentityUnavailable", None, NOW)
    _, _, age = next_outage_note("IdentityUnavailable", first, NOW + timedelta(hours=1, seconds=1))
    assert age >= OUTAGE_GIVE_UP_SECONDS


def test_another_failure_starts_the_count_again() -> None:
    """A non-outage failure overwrites ``last_error`` with the plain type: no note, count 1."""
    assert parse_outage_note("TimeoutError") is None
    assert next_outage_note("IdentityUnavailable", "TimeoutError", NOW)[1:] == (1, 0.0)


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "IdentityUnavailable",
        "IdentityUnavailable (outage x)",
        "IdentityUnavailable (outage 3 since nonsense)",
        "(outage 3 since 2026-12-20T12:00:00Z) trailing",  # only at the END counts
    ],
)
def test_text_that_is_not_a_note_is_not_read(text: str | None) -> None:
    assert parse_outage_note(text) is None


def test_an_old_note_without_a_time_still_counts() -> None:
    assert parse_outage_note("IdentityUnavailable (outage 4)") == OutageNote(4, None)
    assert next_outage_note("IdentityUnavailable", "IdentityUnavailable (outage 4)", NOW)[1:] == (
        5,
        0.0,
    )


def test_the_wait_doubles_from_thirty_seconds_and_stops_at_ten_minutes() -> None:
    assert [outage_delay(n) for n in range(1, 9)] == [30, 60, 120, 240, 480, 600, 600, 600]
    assert outage_delay(10_000) == 600, "a huge count cannot overflow"


@pytest.mark.parametrize("status", [408, 425, 429])
async def test_a_request_timeout_or_too_many_requests_is_an_outage_to_retry(status: int) -> None:
    from tests.test_identity_refusals import client  # the same stand-in transport

    http = client("POST", "/tenants", status, {"code": "x"})
    with pytest.raises(IdentityUnavailable) as caught:
        await http.create_tenant("OPP_1", "x")
    assert is_outage(caught.value)
