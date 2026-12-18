"""``release_cases_of_lost_owners``: commits what the repository released, logs ids only (AC8)."""

from __future__ import annotations

import asyncio
import uuid
from types import TracebackType
from typing import Any

import pytest
import structlog

from app.repository.intake import IntakeRepository, ReleasedCase
from app.runtime.owner_release import release_cases_of_lost_owners

TENANT = uuid.uuid4()


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1


def _released(count: int) -> list[ReleasedCase]:
    return [ReleasedCase(uuid.uuid4(), uuid.uuid4(), TENANT) for _ in range(count)]


def _use(monkeypatch: pytest.MonkeyPatch, released: list[ReleasedCase]) -> FakeSession:
    session = FakeSession()

    async def fake(self: IntakeRepository) -> list[ReleasedCase]:
        return released

    monkeypatch.setattr(IntakeRepository, "release_unqualified_owners", fake)
    return session


async def test_it_commits_once_and_returns_the_count(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _use(monkeypatch, _released(2))
    assert await release_cases_of_lost_owners(lambda: session) == 2  # type: ignore[arg-type]
    assert session.commits == 1


async def test_it_logs_one_event_per_case_with_ids_only(monkeypatch: pytest.MonkeyPatch) -> None:
    cases = _released(2)
    session = _use(monkeypatch, cases)
    with structlog.testing.capture_logs() as logs:
        await release_cases_of_lost_owners(lambda: session)  # type: ignore[arg-type]
    per_case = [e for e in logs if e["event"] == "case_owner_released"]
    assert len(per_case) == 2
    for entry, case in zip(per_case, cases, strict=True):
        assert set(entry) == {
            "event",
            "log_level",
            "onboarding_case_uid",
            "former_owner_uid",
            "tenant_uid",
        }
        assert entry["onboarding_case_uid"] == str(case.case_uid)
        assert entry["former_owner_uid"] == str(case.former_owner_uid)
        assert entry["tenant_uid"] == str(TENANT)
    summary = next(e for e in logs if e["event"] == "case_owners_released")
    assert summary["count"] == 2 and "duration_ms" in summary


async def test_nothing_released_commits_nothing_and_logs_no_info_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _use(monkeypatch, [])
    with structlog.testing.capture_logs() as logs:
        released: Any = await release_cases_of_lost_owners(lambda: session)  # type: ignore[arg-type]
    assert released == 0
    assert session.commits == 0
    assert [e for e in logs if e["log_level"] == "info"] == []


# ------------------------------------------------ the bridge runs the release on its own
class _Signal:
    """Stands in for ``InboxSignal``: each wait is one pass; the bridge stops after ``passes``."""

    def __init__(self, stop: asyncio.Event, passes: int) -> None:
        self.stop, self.left = stop, passes

    async def wait(self, seconds: float) -> None:
        self.left -= 1
        if self.left <= 0:
            self.stop.set()


async def _bridge_passes(
    monkeypatch: pytest.MonkeyPatch, *, passes: int = 1, wake: Any = None, release: Any = None
) -> tuple[list[str], dict[str, int]]:
    """Run ``run_bridge`` for ``passes`` passes with the steps replaced; return the events it
    logged and how often each step ran."""
    from app.temporal import bridge

    calls = {"wake": 0, "release": 0}

    async def _wake(*args: Any, **kwargs: Any) -> int:
        calls["wake"] += 1
        return await wake() if wake else 0

    async def _release(sessions: Any) -> int:
        calls["release"] += 1
        return await release() if release else 0

    async def _alert(sessions: Any, grace: float) -> tuple[int, int]:
        return 0, 0

    monkeypatch.setattr(bridge, "wake_due", _wake)
    monkeypatch.setattr(bridge, "alert_overdue", _alert)
    monkeypatch.setattr(bridge, "release_cases_of_lost_owners", _release)
    stop = asyncio.Event()
    with structlog.testing.capture_logs() as logs:
        await asyncio.wait_for(
            bridge.run_bridge(
                _Signal(stop, passes),  # type: ignore[arg-type]
                None,  # type: ignore[arg-type]
                None,  # type: ignore[arg-type]
                None,  # type: ignore[arg-type]
                fallback_seconds=0.01,
                stop=stop,
            ),
            timeout=5,
        )
    return [e["event"] for e in logs], calls


async def test_each_bridge_pass_runs_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    _, calls = await _bridge_passes(monkeypatch, passes=3)
    assert calls == {"wake": 3, "release": 3}


async def test_a_failing_wake_does_not_stop_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken_wake() -> int:
        raise RuntimeError("the inbox query failed")

    events, calls = await _bridge_passes(monkeypatch, wake=broken_wake)
    assert "inbox_bridge_failed" in events  # the wake failure is still reported
    assert calls["release"] == 1


async def test_a_failing_release_is_logged_by_name_and_the_bridge_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken_release() -> int:
        raise RuntimeError("the release failed")

    events, calls = await _bridge_passes(monkeypatch, passes=2, release=broken_release)
    assert events.count("owner_release_failed") == 2
    assert "inbox_bridge_failed" not in events
    assert calls == {"wake": 2, "release": 2}  # the second pass still woke the cases
