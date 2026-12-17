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
