"""Against a real ClamAV (`docker compose up -d` in this folder). Skipped when none answers.

The EICAR string is the industry-standard harmless test file: every scanner reports it as a virus.
"""

from __future__ import annotations

import io
import os
import zipfile
from collections.abc import AsyncIterator

import pytest
from app.clamd import ClamdClient

HOST = os.getenv("CLAMD_HOST", "127.0.0.1")
PORT = int(os.getenv("CLAMD_PORT", "3310"))
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    for start in range(0, len(data), 1024):
        yield data[start : start + 1024]


@pytest.fixture
async def clamd() -> ClamdClient:
    client = ClamdClient(HOST, PORT, 30)
    if not await client.ping():
        pytest.skip(f"no ClamAV at {HOST}:{PORT}")
    return client


async def test_a_plain_file_is_clean(clamd: ClamdClient) -> None:
    verdict, size = await clamd.scan(_chunks(b"%PDF-1.4 hello " * 100), 10_000_000)
    assert verdict.infected is False
    assert size == 1500


async def test_the_eicar_test_file_is_found(clamd: ClamdClient) -> None:
    verdict, _ = await clamd.scan(_chunks(EICAR), 10_000_000)
    assert verdict.infected is True
    assert verdict.signature is not None and "EICAR" in verdict.signature.upper()


async def test_a_password_protected_file_is_not_called_clean(clamd: ClamdClient) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", b"secret" * 20)
    data = bytearray(buffer.getvalue())
    data[6] |= 1  # "encrypted" flag, local header
    data[data.index(b"PK\x01\x02") + 8] |= 1  # and central directory
    verdict, _ = await clamd.scan(_chunks(bytes(data)), 10_000_000)
    assert verdict.infected is True
    assert verdict.signature is not None and "Encrypted" in verdict.signature
