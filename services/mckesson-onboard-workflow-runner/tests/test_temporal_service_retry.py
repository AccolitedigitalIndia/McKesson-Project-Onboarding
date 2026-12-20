"""run_temporal keeps trying: a server that is away is logged and retried, not a dead task."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from app.config import Settings
from app.temporal import service

SETTINGS = Settings(database_url="postgresql://x/y")


class FakeSignal:
    def __init__(self, _dsn: str) -> None: ...
    async def start(self) -> None: ...
    def wake(self) -> None: ...
    async def close(self) -> None: ...


async def _connect_ok(_settings: Settings) -> Any:
    return object()


def _patch(
    monkeypatch: pytest.MonkeyPatch,
    *,
    worker: Callable[..., Any],
    bridge: Callable[..., Any],
) -> None:
    monkeypatch.setattr(service, "connect", _connect_ok)
    monkeypatch.setattr(service, "InboxSignal", FakeSignal)
    monkeypatch.setattr(service, "run_worker", worker)
    monkeypatch.setattr(service, "run_bridge", bridge)
    monkeypatch.setattr(service, "RETRY_PAUSE_SECONDS", 0.01)
    monkeypatch.setattr(service, "TEARDOWN_SECONDS", 1.0)


async def _idle(*_a: Any, stop: asyncio.Event, **_k: Any) -> None:
    await stop.wait()


async def _until(condition: Callable[[], bool], seconds: float = 10) -> None:
    for _ in range(int(seconds * 10)):
        if condition():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("condition not reached")


def _start(
    stop: asyncio.Event, states: list[bool], clients: list[Any] | None = None
) -> asyncio.Task[None]:
    return asyncio.create_task(
        service.run_temporal(
            SETTINGS,
            stop,
            None,  # type: ignore[arg-type]
            [],
            on_client=(clients.append if clients is not None else None),
            on_state=states.append,
        )
    )


async def test_connect_failure_is_retried_until_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []
    states: list[bool] = []

    async def failing_connect(_settings: Settings) -> Any:
        attempts.append(1)
        raise ConnectionError("server away")

    monkeypatch.setattr(service, "connect", failing_connect)
    monkeypatch.setattr(service, "RETRY_PAUSE_SECONDS", 0.01)
    stop = asyncio.Event()
    task = _start(stop, states)
    await _until(lambda: len(attempts) >= 2)  # logging a failure takes a moment
    stop.set()
    await asyncio.wait_for(task, 2)  # ends cleanly on stop, did not die on the first failure
    assert not any(states)


async def test_a_worker_that_fails_after_connect_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A namespace that does not exist yet: connect works, the worker fails, the next try runs."""
    runs: list[int] = []
    states: list[bool] = []

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("namespace not found")
        on_started()
        await stop.wait()

    _patch(monkeypatch, worker=worker, bridge=_idle)
    stop = asyncio.Event()
    task = _start(stop, states)
    await _until(lambda: len(runs) >= 2 and states[-1:] == [True])
    assert states[-1] is True  # up only after the worker started
    stop.set()
    await asyncio.wait_for(task, 5)
    assert states[-1] is False


async def test_a_bridge_that_fails_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    bridges: list[int] = []
    states: list[bool] = []

    async def bridge(*_a: Any, stop: asyncio.Event, **_k: Any) -> None:
        bridges.append(1)
        if len(bridges) == 1:
            raise RuntimeError("bridge broke")
        await stop.wait()

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        on_started()
        await stop.wait()

    _patch(monkeypatch, worker=worker, bridge=bridge)
    stop = asyncio.Event()
    task = _start(stop, states)
    await _until(lambda: len(bridges) >= 2 and states[-1:] == [True])
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_a_worker_that_returns_without_stop_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs: list[int] = []
    states: list[bool] = []

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        runs.append(1)
        on_started()
        if len(runs) == 1:
            return  # ends by itself
        await stop.wait()

    _patch(monkeypatch, worker=worker, bridge=_idle)
    stop = asyncio.Event()
    task = _start(stop, states)
    await _until(lambda: len(runs) >= 2 and states[-1:] == [True])
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_stop_during_an_attempt_ends_cleanly_and_clears_the_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: list[bool] = []
    clients: list[Any] = []

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        on_started()
        await stop.wait()

    _patch(monkeypatch, worker=worker, bridge=_idle)
    stop = asyncio.Event()
    task = _start(stop, states, clients)
    await _until(lambda: states[-1:] == [True])
    stop.set()
    await asyncio.wait_for(task, 5)  # returns, no error
    assert states[-1] is False
    assert clients[-1] is None  # the dead client is not left for the routes


async def test_a_worker_that_reports_up_after_teardown_started_is_not_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    states: list[bool] = []

    async def slow_worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        await stop.wait()  # starts "late": only reports after the attempt was stopped
        on_started()

    async def failing_bridge(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("bridge broke")

    _patch(monkeypatch, worker=slow_worker, bridge=failing_bridge)
    stop = asyncio.Event()
    task = _start(stop, states)
    await _until(lambda: len(states) >= 1)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert True not in states


async def test_the_pause_starts_again_after_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []
    runs: list[int] = []

    async def worker(
        _settings: Settings, stop: asyncio.Event, on_started: Any = None, **_k: Any
    ) -> None:
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("fails before it starts")
        on_started()
        if len(runs) == 2:
            raise RuntimeError("runs, then fails")
        await stop.wait()

    real_wait_for = asyncio.wait_for

    async def spy(awaitable: Any, timeout: float | None = None) -> Any:
        if timeout is not None and timeout < 1000 and pauses is not None:
            pauses.append(timeout)
        return await real_wait_for(awaitable, timeout)

    _patch(monkeypatch, worker=worker, bridge=_idle)
    monkeypatch.setattr(service.asyncio, "wait_for", spy)
    stop = asyncio.Event()
    task = _start(stop, [])
    await _until(lambda: len(runs) >= 3)
    stop.set()
    await real_wait_for(task, 5)
    # pauses: after the failed start (0.01), then the run that started: back to 0.01, not 0.02
    assert pauses[0] == 0.01
    assert pauses[1] == 0.01
