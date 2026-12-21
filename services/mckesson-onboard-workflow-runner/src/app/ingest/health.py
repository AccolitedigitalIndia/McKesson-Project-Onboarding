"""Liveness for a process that serves nothing else.

The ingest has no API, but an orchestrator needs to know it is working, not just running. The
processing loop calls ``beat`` on every poll and every slice of a retry wait. ``/health`` (liveness)
fails when the beat is older than ``liveness_seconds``: a hung loop is restarted. ``/ready`` is true
once the consumer has started and the loop is alive.

A raw asyncio listener, not a web framework: two fixed paths, GET only, no body, nothing to
authenticate (it says only "ok" or "stale").
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable


class Health:
    def __init__(
        self, liveness_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._liveness = liveness_seconds
        self._clock = clock
        self._last = clock()
        self._started = False

    def mark_started(self) -> None:
        self._started = True
        self.beat()

    def beat(self) -> None:
        self._last = self._clock()

    @property
    def alive(self) -> bool:
        return self._clock() - self._last <= self._liveness

    @property
    def ready(self) -> bool:
        return self._started and self.alive


def _response(status: int, text: str) -> bytes:
    reason = {200: "OK", 404: "Not Found", 405: "Method Not Allowed", 503: "Service Unavailable"}[
        status
    ]
    body = text.encode()
    head = (
        f"HTTP/1.1 {status} {reason}\r\nContent-Type: text/plain\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    )
    return head.encode() + body


def answer(health: Health, request_line: str) -> bytes:
    parts = request_line.split()
    if len(parts) < 2 or parts[0] != "GET":
        return _response(405, "method not allowed")
    if parts[1] == "/health":
        return _response(200, "ok") if health.alive else _response(503, "stale")
    if parts[1] == "/ready":
        return _response(200, "ready") if health.ready else _response(503, "not ready")
    return _response(404, "not found")


async def serve(
    health: Health, port: int, host: str = "0.0.0.0"
) -> asyncio.Server:  # all interfaces: the kubelet probes the pod IP
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            writer.write(answer(health, line.decode("latin-1", "replace")))
            await writer.drain()
        except (TimeoutError, ConnectionError, ValueError, asyncio.LimitOverrunError):
            pass  # a probe that went away, or a request line far too long: close, nothing to report
        finally:
            writer.close()

    return await asyncio.start_server(handle, host, port)
