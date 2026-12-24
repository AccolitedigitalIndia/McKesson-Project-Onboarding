"""A small async client for the ClamAV daemon's `INSTREAM` command.

The wire format (clamd documentation, "INSTREAM"):

* send ``zINSTREAM\\0``;
* send the file in chunks, each as a 4-byte big-endian length followed by the bytes;
* end with a chunk of length 0;
* read the reply up to the closing NUL: ``stream: OK``, ``stream: <signature> FOUND``, or
  ``... ERROR`` (for example ``INSTREAM size limit exceeded. ERROR``).

Nothing is kept in memory beyond one chunk, so a large file does not grow this process.
"""

from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass


class ScannerUnavailable(Exception):
    """clamd could not be reached, timed out, or answered something unexpected."""


class ScanTooLarge(Exception):
    """The file is bigger than the scanner accepts."""


@dataclass(frozen=True)
class ScanVerdict:
    infected: bool
    signature: str | None = None


def parse_reply(reply: str) -> ScanVerdict:
    """Turn clamd's answer into a verdict. Anything but a clear OK or FOUND is an error."""
    text = reply.strip().strip("\0")
    if text.endswith("OK"):
        return ScanVerdict(infected=False)
    if text.endswith("FOUND"):
        # "stream: Eicar-Test-Signature FOUND" -> "Eicar-Test-Signature"
        body = text[: -len("FOUND")].strip()
        signature = body.split(":", 1)[-1].strip() or None
        return ScanVerdict(infected=True, signature=signature)
    if "size limit exceeded" in text.lower():
        raise ScanTooLarge
    raise ScannerUnavailable(f"unexpected reply: {text[:80]}")


class ClamdClient:
    def __init__(self, host: str, port: int, timeout_seconds: float) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout_seconds

    async def _open(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(self._host, self._port), timeout=self._timeout
            )
        except (OSError, TimeoutError) as exc:
            raise ScannerUnavailable(type(exc).__name__) from exc

    async def ping(self) -> bool:
        """True when clamd answers PONG. Used by the readiness probe."""
        try:
            reader, writer = await self._open()
        except ScannerUnavailable:
            return False
        try:
            writer.write(b"zPING\0")
            await writer.drain()
            reply = await asyncio.wait_for(reader.readuntil(b"\0"), timeout=self._timeout)
            return reply.strip(b"\0").strip() == b"PONG"
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            return False
        finally:
            writer.close()

    async def scan(self, chunks: AsyncIterator[bytes], max_bytes: int) -> tuple[ScanVerdict, int]:
        """Stream `chunks` to clamd. Returns the verdict and the number of bytes scanned."""
        reader, writer = await self._open()
        total = 0
        try:
            writer.write(b"zINSTREAM\0")
            async for chunk in chunks:
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise ScanTooLarge
                writer.write(struct.pack("!I", len(chunk)) + chunk)
                await asyncio.wait_for(writer.drain(), timeout=self._timeout)
            writer.write(struct.pack("!I", 0))
            await asyncio.wait_for(writer.drain(), timeout=self._timeout)
            reply = await asyncio.wait_for(reader.readuntil(b"\0"), timeout=self._timeout)
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
            raise ScannerUnavailable(type(exc).__name__) from exc
        finally:
            writer.close()
        return parse_reply(reply.decode("utf-8", errors="replace")), total
