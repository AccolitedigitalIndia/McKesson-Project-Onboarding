"""run_temporal keeps trying: a server that is away is logged and retried, not a dead task."""

import asyncio
from typing import Any

import pytest

from app.config import Settings
from app.temporal import service


async def test_connect_failure_is_retried_until_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []
    states: list[bool] = []

    async def failing_connect(_settings: Settings) -> Any:
        attempts.append(1)
        raise ConnectionError("server away")

    monkeypatch.setattr(service, "connect", failing_connect)
    monkeypatch.setattr(service, "RETRY_PAUSE_SECONDS", 0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(
        service.run_temporal(
            Settings(database_url="postgresql://x/y"),
            stop,
            None,
            [],
            on_state=states.append,  # type: ignore[arg-type]
        )
    )
    for _ in range(100):  # logging a failure takes a moment: wait for the second attempt
        if len(attempts) >= 2:
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 2)  # ends cleanly on stop, did not die on the first failure
    assert len(attempts) >= 2
    assert states and not any(states)


async def test_a_worker_that_fails_after_connect_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A namespace that does not exist yet: connect works, the worker fails, the next try runs."""
    runs: list[int] = []
    states: list[bool] = []

    class FakeSignal:
        def __init__(self, _dsn: str) -> None: ...
        async def start(self) -> None: ...
        def wake(self) -> None: ...
        async def close(self) -> None: ...

    async def connect_ok(_settings: Settings) -> Any:
        return object()

    async def bridge(*_a: Any, stop: asyncio.Event, **_k: Any) -> None:
        await stop.wait()

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("namespace not found")
        on_started()
        await stop.wait()

    monkeypatch.setattr(service, "connect", connect_ok)
    monkeypatch.setattr(service, "InboxSignal", FakeSignal)
    monkeypatch.setattr(service, "run_bridge", bridge)
    monkeypatch.setattr(service, "run_worker", worker)
    monkeypatch.setattr(service, "RETRY_PAUSE_SECONDS", 0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(
        service.run_temporal(
            Settings(database_url="postgresql://x/y"),
            stop,
            None,  # type: ignore[arg-type]
            [],
            on_state=states.append,
        )
    )
    for _ in range(100):
        if len(runs) >= 2 and True in states:
            break
        await asyncio.sleep(0.1)
    assert len(runs) == 2  # the second attempt ran: the loop did not end after the first failure
    assert states[-1] is True  # up only after the worker started
    stop.set()
    await asyncio.wait_for(task, 5)
    assert states[-1] is False
