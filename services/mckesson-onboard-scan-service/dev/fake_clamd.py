"""A stand-in for ClamAV's daemon, for trying the scan-service on a PC without Docker. DEV ONLY.

It speaks the same wire protocol as clamd (PING, zINSTREAM) on 127.0.0.1:3310, but it is NOT an
antivirus: it only reports the harmless EICAR test string as a virus and calls everything else
clean. It proves the plumbing (customer API -> scan-service -> clamd protocol), not detection.

    python dev/fake_clamd.py          # then: pnpm dev
"""

from __future__ import annotations

import asyncio
import struct

HOST, PORT = "127.0.0.1", 3310
EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!"


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        command = await reader.readuntil(b"\0")
        if command.strip(b"\0").strip().lstrip(b"z") == b"PING":
            writer.write(b"PONG\0")
        elif command.strip(b"\0").strip().lstrip(b"z") == b"INSTREAM":
            data = b""
            while True:
                (size,) = struct.unpack("!I", await reader.readexactly(4))
                if size == 0:
                    break
                data += await reader.readexactly(size)
            if EICAR in data:
                writer.write(b"stream: Win.Test.EICAR_HDB-1 FOUND\0")
            else:
                writer.write(b"stream: OK\0")
        else:
            writer.write(b"UNKNOWN COMMAND\0")
        await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionError):
        pass
    finally:
        writer.close()


async def main() -> None:
    server = await asyncio.start_server(handle, HOST, PORT)
    print(f"fake clamd listening on {HOST}:{PORT} (EICAR only; not a real scanner)")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
