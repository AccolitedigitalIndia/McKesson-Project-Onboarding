"""The Blob sink, with a fake container (no network, no Azure)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from integration_core import AuditConfig, ExchangeRecord

from integration_storage import BlobExchangeSink, blob_name

CONFIG = AuditConfig(enabled=True, account_url="https://acct.blob.core.windows.net")


def make_record(**kw: Any) -> ExchangeRecord:
    base: dict[str, Any] = {
        "adapter": "npi",
        "operation": "npi.lookup",
        "method": "GET",
        "url": "https://v.example/api?number=1",
        "attempt": 1,
        "request_headers": {"accept": "application/json"},
        "request_body": None,
        "status_code": 200,
        "response_body": '{"ok":true}',
        "error": None,
        "duration_ms": 12.5,
        "request_id": "req-1",
    }
    return ExchangeRecord(**{**base, **kw})


class FakeContainer:
    def __init__(self, *, fail: bool = False, gate: asyncio.Event | None = None) -> None:
        self.blobs: dict[str, bytes] = {}
        self.kwargs: list[dict[str, Any]] = []
        self.fail = fail
        self.gate = gate
        self.closed = False

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise OSError("storage down")
        self.blobs[name] = data
        self.kwargs.append(kwargs)

    async def close(self) -> None:
        self.closed = True


async def test_a_record_is_uploaded_as_json_in_the_default_hot_tier() -> None:
    container = FakeContainer()
    sink = BlobExchangeSink(CONFIG, container_client=container)
    sink.start()
    await sink.record(make_record())
    await sink.aclose()

    assert len(container.blobs) == 1
    name, data = next(iter(container.blobs.items()))
    assert name.startswith("exchanges/") and "/npi/npi.lookup/req-1-" in name
    assert name.endswith("-1.json")
    body = json.loads(data)
    assert body["schema_version"] == 1 and body["status_code"] == 200 and body["adapter"] == "npi"
    assert container.kwargs[0]["overwrite"] is False
    # written hot: the lifecycle rule moves it to cold after hot_days (no early-deletion charge)
    assert "standard_blob_tier" not in container.kwargs[0]
    assert container.closed and sink.dropped == 0


def test_the_blob_name_is_dated_safe_and_unique() -> None:
    at = datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC)
    a = blob_name(CONFIG, make_record(request_id="../x y"), at)
    b = blob_name(CONFIG, make_record(request_id="../x y"), at)
    assert a.startswith("exchanges/2026/03/04/npi/npi.lookup/") and a != b
    assert ".." not in a and " " not in a and "//" not in a


async def test_a_full_queue_drops_and_counts_without_raising() -> None:
    gate = asyncio.Event()
    sink = BlobExchangeSink(CONFIG, queue_size=1, container_client=FakeContainer(gate=gate))
    sink.start()
    for _ in range(4):
        await sink.record(make_record())
        await asyncio.sleep(0)
    assert sink.dropped >= 2
    gate.set()
    await sink.aclose()


async def test_a_failed_upload_is_counted_and_the_uploader_keeps_going() -> None:
    container = FakeContainer(fail=True)
    sink = BlobExchangeSink(CONFIG, container_client=container)
    sink.start()
    await sink.record(make_record())
    await sink.record(make_record(attempt=2))
    await sink.aclose()
    assert sink.dropped == 2 and container.blobs == {}
