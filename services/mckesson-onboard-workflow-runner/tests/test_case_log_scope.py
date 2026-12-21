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


def _bound_tenant() -> object:
    return structlog.contextvars.get_contextvars().get("tenant_id")


class _Log:
    """A logger that records what was bound at the moment each line was written."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str, object, object]] = []

    def _write(self, level: str, event: str) -> None:
        self.lines.append((level, event, _bound(), _bound_tenant()))

    def info(self, event: str, **_fields: Any) -> None:
        self._write("info", event)

    def warning(self, event: str, **_fields: Any) -> None:
        self._write("warning", event)

    def error(self, event: str, **_fields: Any) -> None:
        self._write("error", event)

    exception = error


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
    fake_log = _Log()
    monkeypatch.setattr(inbox, "log", fake_log)

    async def handler(_session: Any, _case: uuid.UUID, _events: list[Any]) -> None:
        seen.append(_bound())

    session = _Session([])
    result = await inbox.scan_inbox(_sessions(session), handler)  # type: ignore[arg-type]

    assert result.cases == 1
    assert seen == [str(CASE)]  # bound while the handler ran
    assert _bound() is None  # and not left behind
    # the evaluated line is written inside the scope too; no tenant is bound in the inbox (the
    # claim and the pending events carry none, and a query only for the log is not worth it)
    assert fake_log.lines == [("info", "onboarding_evaluated", str(CASE), None)]


async def test_the_scheduler_binds_the_case_while_it_raises_the_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[object] = []

    async def raise_event(*_args: Any, **_kwargs: Any) -> None:
        seen.append(_bound())

    monkeypatch.setattr(scheduled, "_raise", raise_event)
    fake_log = _Log()
    monkeypatch.setattr(scheduled, "log", fake_log)
    tenant = uuid.uuid4()
    due = (uuid.uuid4(), CASE, "workflow.timer.s02_reminder.due", "dedupe-1", tenant)
    session = _Session([due])  # the due query finds one row, then nothing

    delivered = await scheduled.deliver_due(_sessions(session), SimpleNamespace())  # type: ignore[arg-type]

    assert delivered == 1
    assert seen == [str(CASE)]
    # the success line is written inside the scope: the case and the tenant are bound
    assert fake_log.lines == [
        ("info", "scheduled_event_delivered", str(CASE), str(tenant)),
    ]
    assert _bound() is None and _bound_tenant() is None


async def test_the_scheduler_failure_line_carries_the_case_and_the_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def raise_event(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("boom")

    async def set_aside(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(scheduled, "_raise", raise_event)
    monkeypatch.setattr(scheduled, "_set_aside", set_aside)
    fake_log = _Log()
    monkeypatch.setattr(scheduled, "log", fake_log)
    tenant = uuid.uuid4()
    uid = uuid.uuid4()
    due = (uid, CASE, "workflow.timer.s02_reminder.due", "dedupe-1", tenant)
    session = _Session([due, None])

    delivered = await scheduled.deliver_due(_sessions(session), SimpleNamespace())  # type: ignore[arg-type]

    assert delivered == 0
    assert fake_log.lines == [("error", "scheduled_event_failed", str(CASE), str(tenant))]


@pytest.mark.parametrize(("gave_up", "level"), [(0, "warning"), (2, "error")])
async def test_the_inbox_failure_is_a_warning_while_it_will_be_retried_and_an_error_after(
    monkeypatch: pytest.MonkeyPatch, gave_up: int, level: str
) -> None:
    claimed = [CASE]

    async def claim_next(_s: Any, exclude: list[uuid.UUID]) -> uuid.UUID | None:
        return claimed.pop(0) if claimed else None

    async def pending_events(_s: Any, _c: uuid.UUID) -> list[Any]:
        return []

    async def record_failure(*_a: Any, **_k: Any) -> int:
        return gave_up

    monkeypatch.setattr(inbox, "claim_next", claim_next)
    monkeypatch.setattr(inbox, "pending_events", pending_events)
    monkeypatch.setattr(inbox, "record_failure", record_failure)
    fake_log = _Log()
    monkeypatch.setattr(inbox, "log", fake_log)

    async def handler(_s: Any, _c: uuid.UUID, _e: list[Any]) -> None:
        raise RuntimeError("boom")

    result = await inbox.scan_inbox(_sessions(_Session([])), handler)  # type: ignore[arg-type]

    assert result.failed == [CASE]
    assert fake_log.lines == [(level, "onboarding_evaluation_failed", str(CASE), None)]
