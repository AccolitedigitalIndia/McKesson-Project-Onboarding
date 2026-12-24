"""The clamd INSTREAM wire format, against a scripted connection (no daemon, no network)."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator

import pytest
from app.clamd import (
    ClamdClient,
    ScannerUnavailable,
    ScanTooLarge,
    ScanVerdict,
    parse_reply,
)


class FakeWriter:
    def __init__(self) -> None:
        self.sent = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.sent += data

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


def _reader(reply: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(reply)
    reader.feed_eof()
    return reader


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def _connect(monkeypatch: pytest.MonkeyPatch, reply: bytes) -> FakeWriter:
    writer = FakeWriter()

    async def fake_open(host: str, port: int) -> tuple[asyncio.StreamReader, FakeWriter]:
        return _reader(reply), writer

    monkeypatch.setattr("app.clamd.asyncio.open_connection", fake_open)
    return writer


def test_parse_reply_ok_found_and_errors() -> None:
    assert parse_reply("stream: OK\0") == ScanVerdict(infected=False)
    assert parse_reply("stream: Eicar-Test-Signature FOUND\0") == ScanVerdict(
        infected=True, signature="Eicar-Test-Signature"
    )
    with pytest.raises(ScanTooLarge):
        parse_reply("INSTREAM size limit exceeded. ERROR\0")
    with pytest.raises(ScannerUnavailable):
        parse_reply("something odd")


async def test_scan_sends_the_instream_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    writer = _connect(monkeypatch, b"stream: OK\0")
    client = ClamdClient("clamav", 3310, 5)

    verdict, size = await client.scan(_chunks(b"abc", b"de"), max_bytes=100)

    assert verdict.infected is False
    assert size == 5
    assert writer.sent == (
        b"zINSTREAM\0"
        + struct.pack("!I", 3)
        + b"abc"
        + struct.pack("!I", 2)
        + b"de"
        + struct.pack("!I", 0)
    )
    assert writer.closed


async def test_scan_reports_infected(monkeypatch: pytest.MonkeyPatch) -> None:
    _connect(monkeypatch, b"stream: Win.Test.EICAR_HDB-1 FOUND\0")
    verdict, _ = await ClamdClient("clamav", 3310, 5).scan(_chunks(b"x"), 100)
    assert verdict == ScanVerdict(infected=True, signature="Win.Test.EICAR_HDB-1")


async def test_scan_refuses_a_file_over_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    writer = _connect(monkeypatch, b"stream: OK\0")
    with pytest.raises(ScanTooLarge):
        await ClamdClient("clamav", 3310, 5).scan(_chunks(b"a" * 6), max_bytes=5)
    assert writer.closed


async def test_connection_refused_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(host: str, port: int) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr("app.clamd.asyncio.open_connection", refuse)
    with pytest.raises(ScannerUnavailable):
        await ClamdClient("clamav", 3310, 5).scan(_chunks(b"x"), 100)
    assert await ClamdClient("clamav", 3310, 5).ping() is False


async def test_a_dropped_connection_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    _connect(monkeypatch, b"")  # EOF before any reply
    with pytest.raises(ScannerUnavailable):
        await ClamdClient("clamav", 3310, 5).scan(_chunks(b"x"), 100)


async def test_ping_needs_pong(monkeypatch: pytest.MonkeyPatch) -> None:
    _connect(monkeypatch, b"PONG\0")
    assert await ClamdClient("clamav", 3310, 5).ping() is True
