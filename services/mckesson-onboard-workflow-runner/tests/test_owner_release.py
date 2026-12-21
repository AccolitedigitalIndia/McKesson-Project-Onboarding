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
        self.open = False

    async def __aenter__(self) -> FakeSession:
        self.open = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.open = False

    async def commit(self) -> None:
        self.commits += 1


def _released(count: int) -> list[ReleasedCase]:
    return [ReleasedCase(uuid.uuid4(), uuid.uuid4(), TENANT) for _ in range(count)]


def _use(monkeypatch: pytest.MonkeyPatch, released: list[ReleasedCase]) -> FakeSession:
    session = FakeSession()

    async def pairs(self: IntakeRepository) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(uuid.uuid4(), TENANT)]

    async def lost(identity: Any, found: Any) -> list[tuple[uuid.UUID, uuid.UUID]]:
        assert not session.open, "a database session is open while the user-service answers"
        return list(found)

    async def release(self: IntakeRepository, found: Any) -> list[ReleasedCase]:
        return released

    monkeypatch.setattr(IntakeRepository, "owner_case_pairs", pairs)
    monkeypatch.setattr(IntakeRepository, "release_owners", release)
    monkeypatch.setattr("app.runtime.owner_release.unqualified_pairs", lost)
    monkeypatch.setattr("app.runtime.owner_release.current_identity", lambda: None)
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


async def test_one_summary_warning_counts_the_owners_the_user_service_failed_for() -> None:
    from app.identity import IdentityUnavailable
    from app.repository.intake import unqualified_pairs

    keep, gone, down = (uuid.uuid4(), TENANT), (uuid.uuid4(), TENANT), (uuid.uuid4(), TENANT)

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            if user == down[0]:
                raise IdentityUnavailable("down", transient=False)
            return user == keep[0]

    with structlog.testing.capture_logs() as logs:
        lost = await unqualified_pairs(Identity(), [keep, gone, down])  # type: ignore[arg-type]
    assert lost == [gone]
    warnings = [e for e in logs if e["event"] == "owner_checks_failed"]
    assert len(warnings) == 1 and warnings[0]["unanswered"] == 1 and warnings[0]["checked"] == 3
    assert warnings[0]["stopped"] == "none"


async def test_the_pass_stops_asking_when_the_user_service_is_down() -> None:
    from app.identity import IdentityUnavailable
    from app.repository.intake import unqualified_pairs

    pairs = [(uuid.uuid4(), TENANT) for _ in range(10)]
    asked: list[uuid.UUID] = []

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            asked.append(user)
            raise IdentityUnavailable("down", transient=False)

    with structlog.testing.capture_logs() as logs:
        lost = await unqualified_pairs(Identity(), pairs, max_consecutive_failures=3)  # type: ignore[arg-type]
    assert lost == [] and len(asked) == 3  # three failures in a row, then no more calls
    warning = [e for e in logs if e["event"] == "owner_checks_failed"]
    assert len(warning) == 1 and warning[0]["unanswered"] == 10
    assert warning[0]["stopped"] == "service_down"


async def test_the_pass_stops_when_its_time_budget_is_spent() -> None:
    from app.repository.intake import unqualified_pairs

    pairs = [(uuid.uuid4(), TENANT) for _ in range(5)]
    asked: list[uuid.UUID] = []

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            asked.append(user)
            return True

    with structlog.testing.capture_logs() as logs:
        lost = await unqualified_pairs(Identity(), pairs, budget_seconds=0.0)  # type: ignore[arg-type]
    assert lost == [] and asked == []
    assert [e["stopped"] for e in logs if e["event"] == "owner_checks_failed"] == ["budget_spent"]


async def test_a_lone_failure_does_not_stop_the_rest() -> None:
    from app.identity import IdentityUnavailable
    from app.repository.intake import unqualified_pairs

    flaky, gone, gone2 = (uuid.uuid4(), TENANT), (uuid.uuid4(), TENANT), (uuid.uuid4(), TENANT)

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            if user == flaky[0]:
                raise IdentityUnavailable("blip", transient=True)
            return False

    lost = await unqualified_pairs(Identity(), [flaky, gone, gone2])  # type: ignore[arg-type]
    assert lost == [gone, gone2]


# ------------------------------------------------ the bridge runs the release on its own
class _Signal:
    """Stands in for ``InboxSignal``: each wait is one pass; the bridge stops after ``passes``."""

    def __init__(self, stop: asyncio.Event, passes: int) -> None:
        self.stop, self.left = stop, passes

    async def wait(self, seconds: float) -> None:
        await asyncio.sleep(0)  # a real wait yields: a release task of its own gets to run
        self.left -= 1
        if self.left <= 0:
            self.stop.set()


async def _bridge_passes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    passes: int = 1,
    wake: Any = None,
    release: Any = None,
    release_every: float | None = 0,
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
                release_every_seconds=release_every,
            ),
            timeout=5,
        )
    return [e["event"] for e in logs], calls


async def test_each_bridge_pass_runs_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    _, calls = await _bridge_passes(monkeypatch, passes=3)
    assert calls == {"wake": 3, "release": 3}


async def test_the_release_runs_at_its_own_interval_not_on_every_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, calls = await _bridge_passes(monkeypatch, passes=3, release_every=3600)
    assert calls == {"wake": 3, "release": 1}  # the first pass only


async def test_the_release_interval_defaults_to_the_fallback_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # three quick passes, a fallback interval (0.01 s) longer than they take: one release
    _, calls = await _bridge_passes(monkeypatch, passes=3, release_every=None)
    assert calls["wake"] == 3 and calls["release"] == 1


async def test_a_slow_release_does_not_hold_up_the_next_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    never = asyncio.Event()

    async def slow_release() -> int:
        started.set()
        await never.wait()  # the user-service never answers
        return 0

    _, calls = await _bridge_passes(monkeypatch, passes=3, release=slow_release)
    assert started.is_set()
    assert calls == {"wake": 3, "release": 1}  # the passes went on; one release at a time


async def test_pairs_come_in_a_random_order_so_a_stopped_pass_does_not_starve_the_same_ones() -> (
    None
):
    import random

    from app.repository.intake import unqualified_pairs

    pairs = [(uuid.uuid4(), TENANT) for _ in range(10)]
    always_failing = {p[0] for p in pairs[:3]}  # the first three in the database's order
    asked: set[uuid.UUID] = set()

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            from app.identity import IdentityUnavailable

            if user in always_failing:
                raise IdentityUnavailable("bad data", transient=False)
            asked.add(user)
            return True

    class Result:
        def all(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
            return list(pairs)

    class Session:
        async def execute(self, *args: Any, **kwargs: Any) -> Result:
            return Result()

    random.seed(7)
    repo = IntakeRepository(Session())  # type: ignore[arg-type]
    for _ in range(60):
        await unqualified_pairs(Identity(), await repo.owner_case_pairs())  # type: ignore[arg-type]
    assert asked == {p[0] for p in pairs[3:]}  # every healthy owner is asked in the end


async def test_a_budget_spent_part_way_keeps_what_was_already_found() -> None:
    from types import SimpleNamespace

    from app.repository import intake
    from app.repository.intake import unqualified_pairs

    pairs = [(uuid.uuid4(), TENANT) for _ in range(4)]
    ticks = iter([0.0, 0.0, 10.0, 20.0, 30.0])  # start, check 1, check 2, check 3 (spent)

    class Identity:
        async def is_staff_of_tenant(self, user: uuid.UUID, tenant: uuid.UUID) -> bool:
            return False  # everyone asked has lost access

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(intake, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
        with structlog.testing.capture_logs() as logs:
            lost = await unqualified_pairs(Identity(), pairs, budget_seconds=15.0)  # type: ignore[arg-type]
    assert lost == pairs[:2]  # asked before the budget ran out
    assert [e["stopped"] for e in logs if e["event"] == "owner_checks_failed"] == ["budget_spent"]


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
