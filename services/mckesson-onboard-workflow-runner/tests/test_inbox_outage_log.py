"""The inbox outage and failure lines: level and outcome (MPL-1183).

``inbox_outage_gave_up`` and ``onboarding_evaluation_failed``: ERROR/failure when an event ran out
of attempts, else WARNING/retry (``skipped`` when there were no events: nothing recorded, nothing
retried). ``onboarding_evaluation_deferred``: WARNING/retry. No database.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.identity import IdentityUnavailable
from app.runtime import inbox

CASE = uuid.uuid4()
OLD = "IdentityUnavailable (outage 9 since 2020-01-01T00:00:00Z)"


class _Session:
    async def rollback(self) -> None:
        return None

    async def commit(self) -> None:
        return None


def _sessions() -> Callable[[], Any]:
    class _Scope:
        async def __aenter__(self) -> _Session:
            return _Session()

        async def __aexit__(self, *_exc: object) -> None:
            return None

    return lambda: _Scope()


def _events(count: int, last_error: str | None) -> list[Any]:
    return [SimpleNamespace(inbox_uid=uuid.uuid4(), last_error=last_error) for _ in range(count)]


async def _scan(
    monkeypatch: pytest.MonkeyPatch, events: list[Any], gave_up: int, error: Exception
) -> list[dict[str, Any]]:
    claimed = [CASE]

    async def claim_next(_s: Any, exclude: list[uuid.UUID]) -> uuid.UUID | None:
        return claimed.pop(0) if claimed else None

    async def pending_events(_s: Any, _c: uuid.UUID) -> list[Any]:
        return events

    async def record_failure(*_a: Any, **_k: Any) -> int:
        return gave_up

    async def record_outage(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(inbox, "claim_next", claim_next)
    monkeypatch.setattr(inbox, "pending_events", pending_events)
    monkeypatch.setattr(inbox, "record_failure", record_failure)
    monkeypatch.setattr(inbox, "record_outage", record_outage)

    async def handler(_s: Any, _c: uuid.UUID, _e: list[Any]) -> None:
        raise error

    with capture_logs() as logs:
        await inbox.scan_inbox(_sessions(), handler)  # type: ignore[arg-type]
    return logs


def _line(logs: list[dict[str, Any]], event: str) -> dict[str, Any]:
    [line] = [e for e in logs if e["event"] == event]
    return line


async def test_a_fresh_outage_is_deferred_as_a_retry_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs = await _scan(monkeypatch, _events(2, None), 0, IdentityUnavailable("down"))

    line = _line(logs, "onboarding_evaluation_deferred")
    assert (line["log_level"], line["category"], line["outcome"]) == ("warning", "job", "retry")
    events = {e["event"] for e in logs}
    assert not events & {"inbox_outage_gave_up", "onboarding_evaluation_failed"}


@pytest.mark.parametrize(
    ("gave_up", "level", "outcome"), [(2, "error", "failure"), (0, "warning", "retry")]
)
async def test_an_outage_that_gave_up_is_an_error_only_when_an_event_ran_out(
    monkeypatch: pytest.MonkeyPatch, gave_up: int, level: str, outcome: str
) -> None:
    logs = await _scan(monkeypatch, _events(2, OLD), gave_up, IdentityUnavailable("down"))

    for event in ("inbox_outage_gave_up", "onboarding_evaluation_failed"):
        line = _line(logs, event)
        assert (line["log_level"], line["category"], line["outcome"]) == (level, "job", outcome)
    assert "onboarding_evaluation_deferred" not in {e["event"] for e in logs}


async def test_a_failure_with_no_events_is_skipped_not_a_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs = await _scan(monkeypatch, [], 0, RuntimeError("boom"))

    line = _line(logs, "onboarding_evaluation_failed")
    assert (line["log_level"], line["outcome"]) == ("warning", "skipped")


def test_the_outcome_of_a_give_up_follows_the_events_and_the_attempts() -> None:
    event = [uuid.uuid4()]
    assert inbox._gave_up_outcome(0, []) == "skipped"
    assert inbox._gave_up_outcome(0, event) == "retry"
    assert inbox._gave_up_outcome(3, event) == "failure"
    assert inbox._gave_up_outcome(3, []) == "failure"
