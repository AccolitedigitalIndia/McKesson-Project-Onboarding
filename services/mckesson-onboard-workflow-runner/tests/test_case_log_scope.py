"""The inbox and the scheduler bind the case to the log lines of the work they do (MPL-1183, AC1).

No database: a fake session stands in, and the functions that read the database are replaced. The
point is the loop itself (it must run) and that ``onboarding_id`` is bound while the work runs and
gone afterwards.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
import structlog

from app.runtime import inbox, scheduled

CASE = uuid.uuid4()


class _Session:
    """Enough of an AsyncSession for the loops: it answers the due-event query once."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows
        self.commits = 0

    async def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        row = self.rows.pop(0) if self.rows else None
        return SimpleNamespace(first=lambda: row)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass


def _sessions(session: _Session) -> Callable[[], Any]:
    class _Scope:
        async def __aenter__(self) -> _Session:
            return session

        async def __aexit__(self, *_exc: object) -> None:
            return None

    return lambda: _Scope()


def _bound() -> object:
    return structlog.contextvars.get_contextvars().get("onboarding_id")


async def test_the_inbox_binds_the_case_while_it_evaluates_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claimed = [CASE]

    async def claim_next(_session: Any, exclude: list[uuid.UUID]) -> uuid.UUID | None:
        return claimed.pop(0) if claimed else None

    async def pending_events(_session: Any, _case: uuid.UUID) -> list[Any]:
        return []

    async def unfinished(_session: Any, _uids: list[uuid.UUID]) -> bool:
        return False

    async def notify_pending(_session: Any, _case: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(inbox, "claim_next", claim_next)
    monkeypatch.setattr(inbox, "pending_events", pending_events)
    monkeypatch.setattr(inbox, "unfinished", unfinished)
    monkeypatch.setattr(inbox, "notify_pending", notify_pending)
    seen: list[object] = []

    async def handler(_session: Any, _case: uuid.UUID, _events: list[Any]) -> None:
        seen.append(_bound())

    session = _Session([])
    result = await inbox.scan_inbox(_sessions(session), handler)  # type: ignore[arg-type]

    assert result.cases == 1
    assert seen == [str(CASE)]  # bound while the handler ran
    assert _bound() is None  # and not left behind


async def test_the_scheduler_binds_the_case_while_it_raises_the_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[object] = []

    async def raise_event(*_args: Any, **_kwargs: Any) -> None:
        seen.append(_bound())

    monkeypatch.setattr(scheduled, "_raise", raise_event)
    due = (uuid.uuid4(), CASE, "workflow.timer.s02_reminder.due", "dedupe-1")
    session = _Session([due])  # the due query finds one row, then nothing

    delivered = await scheduled.deliver_due(_sessions(session), SimpleNamespace())  # type: ignore[arg-type]

    assert delivered == 1
    assert seen == [str(CASE)]
    assert _bound() is None
