"""deliver_one: a transient failure leaves the event scheduled and the timer asks again after
``DEFER_SECONDS``; a permanent one sets the event aside. No database: the session is a stand-in."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError

from app.runtime import scheduled


class _Result:
    def first(self) -> tuple[Any, ...]:
        # onboarding_case_uid, event_type, dedupe_key, seconds left (due now), tenant_uid
        return (uuid.uuid4(), "timer.fired", "k1", 0.0, uuid.uuid4())


class _Session:
    def __init__(self) -> None:
        self.rolled_back = False

    async def execute(self, *_args: Any, **_kwargs: Any) -> _Result:
        return _Result()

    async def rollback(self) -> None:
        self.rolled_back = True

    async def commit(self) -> None:
        pass


def _sessions(session: _Session) -> Any:
    @asynccontextmanager
    async def factory() -> AsyncIterator[_Session]:
        yield session

    return factory


def _fail_with(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> list[str]:
    async def boom(*_args: Any, **_kwargs: Any) -> None:
        raise exc

    set_aside: list[str] = []

    async def record(_sessions: Any, _uid: uuid.UUID, error_type: str) -> None:
        set_aside.append(error_type)

    monkeypatch.setattr(scheduled, "_raise", boom)
    monkeypatch.setattr(scheduled, "_set_aside", record)
    return set_aside


@pytest.mark.parametrize(
    "exc",
    [
        OperationalError("SELECT 1", {}, ConnectionResetError("reset")),
        TimeoutError(),
        ConnectionError("gone"),
    ],
)
async def test_a_transient_failure_defers_the_timer_and_nothing_is_set_aside(
    monkeypatch: pytest.MonkeyPatch, exc: BaseException
) -> None:
    set_aside = _fail_with(monkeypatch, exc)
    session = _Session()
    left = await scheduled.deliver_one(_sessions(session), object(), uuid.uuid4())  # type: ignore[arg-type]
    assert left == scheduled.DEFER_SECONDS
    assert session.rolled_back
    assert set_aside == []


@pytest.mark.parametrize("exc", [ValueError("bad data"), KeyError("x")])
async def test_a_permanent_failure_sets_the_event_aside(
    monkeypatch: pytest.MonkeyPatch, exc: BaseException
) -> None:
    set_aside = _fail_with(monkeypatch, exc)
    session = _Session()
    left = await scheduled.deliver_one(_sessions(session), object(), uuid.uuid4())  # type: ignore[arg-type]
    assert left == 0.0
    assert set_aside == [type(exc).__name__]


def test_is_transient() -> None:
    assert scheduled.is_transient(TimeoutError())
    assert scheduled.is_transient(ConnectionError())
    assert not scheduled.is_transient(ValueError())
