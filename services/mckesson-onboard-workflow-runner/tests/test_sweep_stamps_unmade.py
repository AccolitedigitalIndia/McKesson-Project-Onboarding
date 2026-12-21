"""``raise_missing_staff_tasks``: a row that gets no task goes to the back of the line, whether the
task failed (an error) or was simply not made (no such onboarding). Every dead-lettered row is
swept, not only setup rows. No database:
the session and ``_raise_staff_task`` are fakes."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.executor import outbox


class FakeSession:
    """Answers the one SELECT with the given rows and records every other statement."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows
        self.updates: list[dict[str, Any]] = []
        self.committed = False

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        sql = str(statement)
        if sql.lstrip().upper().startswith("SELECT"):
            return SimpleNamespace(all=lambda: self.rows)
        self.updates.append(params or {})
        return SimpleNamespace()

    def begin_nested(self) -> FakeSession:
        return self

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True


def row(uid: uuid.UUID) -> tuple[Any, ...]:
    payload = {"operation": "setup.lookup"}
    return (uid, uuid.uuid4(), uuid.uuid4(), None, "call_adapter", payload, 3, "k", 5.0, "Boom")


def sessions_of(session: FakeSession) -> Any:
    return lambda: session


async def test_a_row_that_makes_no_task_without_an_error_is_stamped_and_not_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made_row, unmade_row, failed_row = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        if item.uid == failed_row:
            raise RuntimeError("bad data")
        return item.uid == made_row

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    session = FakeSession([row(made_row), row(unmade_row), row(failed_row)])

    assert await outbox.raise_missing_staff_tasks(sessions_of(session)) == 1  # type: ignore[arg-type]

    assert session.committed
    assert len(session.updates) == 1
    assert set(session.updates[0]["uids"]) == {unmade_row, failed_row}


async def test_nothing_is_stamped_when_every_row_made_its_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        return True

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    session = FakeSession([row(uuid.uuid4()), row(uuid.uuid4())])

    assert await outbox.raise_missing_staff_tasks(sessions_of(session)) == 2  # type: ignore[arg-type]
    assert session.updates == []


class RecordingSession(FakeSession):
    """Also remembers the parameters of the SELECT."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        super().__init__(rows)
        self.selects: list[dict[str, Any]] = []

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        if str(statement).lstrip().upper().startswith("SELECT"):
            self.selects.append(params or {})
        return await super().execute(statement, params)


async def test_a_row_that_made_no_task_is_left_alone_until_the_back_off_has_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stuck = uuid.uuid4()
    attempts: list[uuid.UUID] = []

    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        attempts.append(item.uid)
        return False

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    first = RecordingSession([row(stuck)])
    await outbox.raise_missing_staff_tasks(sessions_of(first))  # type: ignore[arg-type]
    assert first.selects[0]["skip"] == []
    assert attempts == [stuck]

    second = RecordingSession(
        []
    )  # the database no longer hands the row out: it is in the skip list
    await outbox.raise_missing_staff_tasks(sessions_of(second))  # type: ignore[arg-type]
    assert second.selects[0]["skip"] == [stuck]

    # an hour later the row is tried again
    monkeypatch.setitem(
        outbox._sweep_tried, stuck, outbox._sweep_tried[stuck] - outbox.SWEEP_BACKOFF_SECONDS - 1
    )
    third = RecordingSession([row(stuck)])
    await outbox.raise_missing_staff_tasks(sessions_of(third))  # type: ignore[arg-type]
    assert third.selects[0]["skip"] == []
    assert attempts == [stuck, stuck]


async def test_a_row_hit_by_an_outage_is_stamped_but_not_backed_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    down, bad = uuid.uuid4(), uuid.uuid4()

    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        if item.uid == down:
            raise ApiError(503, "identity_unavailable", "user-service is down")
        raise RuntimeError("bad data")

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    session = FakeSession([row(down), row(bad)])

    assert await outbox.raise_missing_staff_tasks(sessions_of(session)) == 0  # type: ignore[arg-type]

    # both go to the back of the line, but only the bad one is left alone for an hour
    assert set(session.updates[0]["uids"]) == {down, bad}
    assert set(outbox._sweep_tried) == {bad}


async def test_a_failed_commit_backs_nothing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    stuck = uuid.uuid4()

    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        return False

    class FailingCommit(FakeSession):
        async def commit(self) -> None:
            raise RuntimeError("commit failed")

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    session = FailingCommit([row(stuck)])

    with pytest.raises(RuntimeError, match="commit failed"):
        await outbox.raise_missing_staff_tasks(sessions_of(session))  # type: ignore[arg-type]

    assert outbox._sweep_tried == {}


async def test_the_sweep_takes_every_dead_letter_without_a_task_not_only_setup_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed immediate Team Lead task (an outside call, a notice, a task) is repaired too: the
    SELECT does not narrow to setup operations, and each row reaches ``_raise_staff_task``."""
    seen: list[str] = []
    selects: list[str] = []

    class Recording(FakeSession):
        async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
            if str(statement).lstrip().upper().startswith("SELECT"):
                selects.append(" ".join(str(statement).split()))
            return await super().execute(statement, params)

    async def fake_raise(session: Any, item: Any, error_type: str) -> bool:
        seen.append(item.action_type)
        return True

    monkeypatch.setattr(outbox, "_raise_staff_task", fake_raise)
    monkeypatch.setattr(outbox, "_sweep_tried", {})
    notice = (uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), None, "send_notice", {}, 3, "k", 5.0, "X")
    session = Recording([row(uuid.uuid4()), notice])

    assert await outbox.raise_missing_staff_tasks(sessions_of(session)) == 2  # type: ignore[arg-type]
    assert seen == ["call_adapter", "send_notice"]
    [select] = selects
    assert "status = 'dead_letter'" in select
    assert "action_type" not in select.split("FROM runtime.outbox_action o", 1)[1]
    assert "operation" not in select
