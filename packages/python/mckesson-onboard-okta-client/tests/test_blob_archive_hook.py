"""`BlobExchangeArchive` can be reused by another archive: it names its blobs and its log events
through two class attributes and one method. The defaults must stay exactly what Okta had."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from okta_client.blob_archive import BlobExchangeArchive
from structlog.testing import capture_logs


class FakeContainer:
    def __init__(self, fail_with: Exception | None = None) -> None:
        self.names: list[str] = []
        self.fail_with = fail_with
        self.closed = False

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.names.append(name)

    async def close(self) -> None:
        self.closed = True


class OtherArchive(BlobExchangeArchive):
    EVENT_PREFIX = "x_archive"
    WORKER_NAME = "x-archive-uploader"

    def blob_name_for(self, record: dict[str, Any]) -> str:
        return f"x/{record['response_id']}.json"


def _record(**extra: Any) -> dict[str, Any]:
    return {
        "time": datetime(2026, 12, 10, 9, 30, tzinfo=UTC).isoformat(),
        "request_id": "req-1",
        "response_id": "resp-1",
        **extra,
    }


async def _drain(archive: BlobExchangeArchive, record: dict[str, Any]) -> None:
    archive.start()
    archive.submit(record)
    await archive.aclose()


async def test_subclass_controls_the_blob_name() -> None:
    container = FakeContainer()
    archive = OtherArchive(account_url="https://a", container="c", container_client=container)

    await _drain(archive, _record())

    assert container.names == ["x/resp-1.json"]


async def test_subclass_controls_the_log_event_names() -> None:
    container = FakeContainer(fail_with=OSError("boom"))
    archive = OtherArchive(account_url="https://a", container="c", container_client=container)

    with capture_logs() as logs:
        await _drain(archive, _record())

    events = [entry["event"] for entry in logs]
    assert "x_archive_write_failed" in events
    assert not any(event.startswith("okta_") for event in events)
    assert archive.dropped == 1


async def test_a_full_queue_logs_with_the_subclass_prefix() -> None:
    archive = OtherArchive(
        account_url="https://a", container="c", queue_size=1, container_client=FakeContainer()
    )
    archive.submit(_record())  # not started: nothing consumes the queue

    with capture_logs() as logs:
        archive.submit(_record())

    assert [entry["event"] for entry in logs] == ["x_archive_dropped"]


async def test_the_defaults_are_unchanged_for_okta() -> None:
    container = FakeContainer(fail_with=OSError("boom"))
    archive = BlobExchangeArchive(
        account_url="https://a", container="c", container_client=container
    )

    with capture_logs() as logs:
        await _drain(archive, _record())

    assert "okta_archive_write_failed" in [entry["event"] for entry in logs]

    ok = FakeContainer()
    archive = BlobExchangeArchive(account_url="https://a", container="c", container_client=ok)
    await _drain(archive, _record())
    assert ok.names[0].startswith("okta/2026/12/10/")


@pytest.mark.parametrize("attribute", ["EVENT_PREFIX", "WORKER_NAME"])
def test_the_class_attributes_exist_with_the_okta_values(attribute: str) -> None:
    expected = {"EVENT_PREFIX": "okta_archive", "WORKER_NAME": "okta-archive-uploader"}
    assert getattr(BlobExchangeArchive, attribute) == expected[attribute]
