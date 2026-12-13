"""The receiving end of the signal: a connection that listens, and an event that says "scan".

The API (the event listener) sends ``pg_notify('workflow_inbox', ...)`` when it stores an event.
This class holds one dedicated connection that ``LISTEN``s on that channel and turns any signal
into a single flag. The consumer waits on the flag, and when it is set it scans the inbox table.

* **The signal carries no data.** The receiver ignores the message, so a lost or duplicated signal
  costs a delay, never an event. The consumer also scans on a timer, which is what makes it safe.
* **Signals coalesce.** Ten events in a burst set the flag once; one scan drains them all.
* **The flag is cleared before the scan starts**, so a signal that arrives during the scan is not
  lost: it sets the flag again and the next wait returns at once.
* **A dropped connection is rebuilt**, with a growing delay, and the flag is set on every
  (re)connection, because signals sent while the connection was down are gone.
* The connection is outside the pool: a listening connection is held for as long as the service
  runs, and a pooled one would also be reset between uses.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import asyncpg
from mckesson_logging import get_logger

from app.channels import INBOX_CHANNEL

log = get_logger(__name__)

MAX_RECONNECT_DELAY = 30.0


class InboxSignal:
    def __init__(
        self, dsn: str, channel: str = INBOX_CHANNEL, reconnect_delay: float = 1.0
    ) -> None:
        self._dsn = dsn
        self._channel = channel
        self._base_delay = reconnect_delay
        self._flag = asyncio.Event()
        self._connected = asyncio.Event()
        self._closing = False
        self._task: asyncio.Task[None] | None = None
        self._server_pid: int | None = None

    # ------------------------------------------------------------------ use
    async def start(self, timeout: float = 10.0) -> None:
        """Start listening. Returns once the first connection is up, or raises on timeout."""
        self._closing = False
        self._task = asyncio.create_task(self._run(), name="inbox-signal")
        await asyncio.wait_for(self._connected.wait(), timeout)

    async def close(self) -> None:
        self._closing = True
        self._flag.set()  # whoever waits wakes up and sees the consumer is stopping
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def wait(self, timeout: float) -> bool:
        """Wait for a signal. True if one came (the flag is cleared), False after the timeout."""
        try:
            await asyncio.wait_for(self._flag.wait(), timeout)
        except TimeoutError:
            return False
        self._flag.clear()
        return True

    def wake(self) -> None:
        """Set the flag without a signal: for a caller in the same process, and for tests."""
        self._flag.set()

    @property
    def server_pid(self) -> int | None:
        """The Postgres backend of the listening connection (for tests and for diagnosis)."""
        return self._server_pid

    # ------------------------------------------------------------------ the connection
    def _on_signal(self, _conn: Any, _pid: int, _channel: str, _payload: str) -> None:
        self._flag.set()

    async def _run(self) -> None:
        delay = self._base_delay
        while not self._closing:
            lost = asyncio.Event()
            conn: asyncpg.Connection | None = None
            try:
                conn = await asyncpg.connect(self._dsn)
                conn.add_termination_listener(lambda _c, gone=lost: gone.set())
                await conn.add_listener(self._channel, self._on_signal)
                self._server_pid = conn.get_server_pid()
                delay = self._base_delay
                log.info("inbox_signal_listening", channel=self._channel)
                self._connected.set()
                self._flag.set()  # anything sent while we were not listening is gone: scan
                await lost.wait()
                log.warning("inbox_signal_connection_lost", channel=self._channel)
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
                log.warning(
                    "inbox_signal_connect_failed",
                    error_type=type(exc).__name__,
                    retry_in_seconds=delay,
                )
            finally:
                self._server_pid = None
                if conn is not None and not conn.is_closed():
                    with contextlib.suppress(Exception):
                        await conn.close(timeout=2)
            if self._closing:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RECONNECT_DELAY)
