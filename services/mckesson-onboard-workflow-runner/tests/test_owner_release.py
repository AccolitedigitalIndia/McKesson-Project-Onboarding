"""``release_cases_of_lost_owners``: commits what the repository released, logs ids only (AC8)."""

from __future__ import annotations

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
