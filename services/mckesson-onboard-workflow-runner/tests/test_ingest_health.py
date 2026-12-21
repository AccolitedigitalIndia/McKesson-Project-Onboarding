"""Liveness of a process with no API: the beat, the two paths, and a real socket."""

from __future__ import annotations

import asyncio

import pytest

from app.ingest.health import Health, answer, serve


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_alive_until_the_beat_is_older_than_the_limit() -> None:
    clock = Clock()
    h = Health(60, clock)
    assert h.alive and not h.ready, "not ready until the consumer has started"
    h.mark_started()
    assert h.ready
    clock.now += 61
    assert not h.alive and not h.ready
    h.beat()
    assert h.alive and h.ready


@pytest.mark.parametrize(
    ("line", "status"),
    [
        ("GET /health HTTP/1.1", b"200"),
        ("GET /ready HTTP/1.1", b"503"),
        ("GET /other HTTP/1.1", b"404"),
        ("POST /health HTTP/1.1", b"405"),
        ("", b"405"),
    ],
)
def test_the_paths(line: str, status: bytes) -> None:
    assert answer(Health(60), line).split()[1] == status


async def test_it_answers_over_a_real_socket_and_goes_stale() -> None:
    clock = Clock()
    h = Health(60, clock)
    h.mark_started()
    server = await serve(h, 0, "127.0.0.1")
    port = server.sockets[0].getsockname()[1]

    async def get(path: str) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        await writer.drain()
        data = await reader.read()
        writer.close()
        return data

    try:
        assert (await get("/health")).startswith(b"HTTP/1.1 200")
        assert (await get("/ready")).startswith(b"HTTP/1.1 200")
        clock.now += 120
        assert (await get("/health")).startswith(b"HTTP/1.1 503")
    finally:
        server.close()
        await server.wait_closed()


async def test_a_request_line_far_too_long_is_closed_without_an_unhandled_error() -> None:
    h = Health(60)
    h.mark_started()
    server = await serve(h, 0, "127.0.0.1")
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET /" + b"a" * 200_000)
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), timeout=5) == b""
    writer.close()
    server.close()
    await server.wait_closed()
