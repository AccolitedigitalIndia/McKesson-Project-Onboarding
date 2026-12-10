from __future__ import annotations

from typing import Any

import pytest
from structlog.testing import capture_logs

pytest.importorskip("azure.storage.blob")

from thirdparty_client.blob import ThirdPartyBlobArchive  # noqa: E402

RECORD: dict[str, Any] = {
    "time": "2026-12-10T09:30:15.123+00:00",
    "response_id": "abc-123",
    "third_party_service": "npi_lookup",
}


class FakeContainer:
    def __init__(self, fail: Exception | None = None) -> None:
        self.uploads: list[tuple[str, bytes, dict[str, Any]]] = []
        self.fail = fail

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
        if self.fail is not None:
            raise self.fail
        self.uploads.append((name, data, kwargs))

    async def close(self) -> None:
        pass


async def test_a_record_is_uploaded_to_the_cold_tier_under_the_thirdparty_path() -> None:
    container = FakeContainer()
    archive = ThirdPartyBlobArchive(
        account_url="https://a.blob.core.windows.net", container="c", container_client=container
    )
    archive.start()
    archive.submit(RECORD)
    await archive.aclose()

    [(name, data, kwargs)] = container.uploads
    assert name == "thirdparty/npi_lookup/2026/12/10/093015123-abc-123.json"
    assert b'"response_id": "abc-123"' in data
    assert kwargs["standard_blob_tier"].value == "Cold"
    assert kwargs["overwrite"] is False


async def test_a_failed_upload_is_counted_and_logged_with_the_thirdparty_event() -> None:
    archive = ThirdPartyBlobArchive(
        account_url="https://a.blob.core.windows.net",
        container="c",
        container_client=FakeContainer(fail=OSError("down")),
    )
    with capture_logs() as logs:
        archive.start()
        archive.submit(RECORD)
        await archive.aclose()

    assert archive.dropped == 1
    assert "thirdparty_archive_write_failed" in [entry["event"] for entry in logs]
