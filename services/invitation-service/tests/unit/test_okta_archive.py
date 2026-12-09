"""Cold-storage archive of Okta exchanges: blob writes, failure isolation, config, end to end."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.main import create_app
from app.okta_archive import BlobExchangeArchive, blob_name
from azure.core.exceptions import ServiceRequestError
from azure.storage.blob import StandardBlobTier
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.conftest import SettingsFactory


class FakeContainer:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.blobs: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        self.closed = False

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
        if self.fail:
            raise ServiceRequestError("https://stmckessondev01.blob.core.windows.net refused")
        self.blobs.append((name, json.loads(data), kwargs))

    async def close(self) -> None:
        self.closed = True


def _archive(container: FakeContainer, **kwargs: Any) -> BlobExchangeArchive:
    return BlobExchangeArchive(
        account_url="https://x.blob.core.windows.net",
        container="okta-exchanges",
        container_client=container,
        **kwargs,
    )


def test_blob_name_is_dated_and_safe() -> None:
    now = datetime(2026, 11, 23, 9, 5, 7, 123456, tzinfo=UTC)
    name = blob_name({"request_id": "../abc-123"}, now)
    assert name.startswith("okta/2026/11/23/090507123-abc-123-")
    assert name.endswith(".json")
    assert blob_name({}, now).startswith("okta/2026/11/23/090507123-no-request-")


async def test_records_are_uploaded_as_cold_json_and_drained_on_close() -> None:
    container = FakeContainer()
    archive = _archive(container)
    archive.start()
    archive.submit({"request_id": "r1", "n": 1})
    archive.submit({"request_id": "r2", "n": 2})
    await archive.aclose()

    assert [b[1]["n"] for b in container.blobs] == [1, 2]
    _, _, kwargs = container.blobs[0]
    assert kwargs["standard_blob_tier"] == StandardBlobTier.COLD
    assert kwargs["overwrite"] is False
    assert kwargs["content_settings"].content_type == "application/json"
    assert container.closed


async def test_a_failed_upload_is_skipped_and_the_uploader_keeps_going() -> None:
    container = FakeContainer(fail=True)
    archive = _archive(container)
    archive.start()
    archive.submit({"n": 1})
    await asyncio.sleep(0.05)  # let the uploader hit the failure
    container.fail = False
    archive.submit({"n": 2})
    await archive.aclose()
    assert [b[1]["n"] for b in container.blobs] == [2]


async def test_a_full_queue_drops_records_instead_of_blocking() -> None:
    container = FakeContainer()
    archive = _archive(container, queue_size=1)  # not started: nothing drains the queue
    archive.submit({"n": 1})
    archive.submit({"n": 2})  # must not raise or block
    archive.start()
    await archive.aclose()
    assert [b[1]["n"] for b in container.blobs] == [1]


def test_enabling_the_archive_requires_an_https_account_url(
    make_settings: SettingsFactory,
) -> None:
    with pytest.raises(ValidationError, match="OKTA_ARCHIVE_ACCOUNT_URL"):
        make_settings(okta_archive_enabled=True)
    with pytest.raises(ValidationError, match="OKTA_ARCHIVE_ACCOUNT_URL"):
        make_settings(okta_archive_enabled=True, okta_archive_account_url="http://x")
    ok = make_settings(okta_archive_enabled=True, okta_archive_account_url="https://x.blob/")
    assert ok.okta_archive_account_url == "https://x.blob"
    assert make_settings().okta_archive_enabled is False  # off by default
    assert isinstance(ok, Settings)


class ListSink:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def submit(self, record: dict[str, Any]) -> None:
        self.records.append(record)


def test_an_invitation_archives_every_okta_call_without_secrets(
    make_settings: SettingsFactory,
) -> None:
    def okta(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lifecycle/activate"):
            return httpx.Response(200, json={"activationToken": "SECRET-ACTIVATION"})
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    def user_service(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        # POST creates (201); the later PATCH of the Okta details answers 200
        return httpx.Response(
            201 if request.method == "POST" else 200,
            json={
                "uid": "00000000-0000-0000-0000-0000000000aa",
                "email": "dr.patel@example.com",
                "display_name": "Dr Patel",
                "status": "invited",
                "tenant_uids": ["00000000-0000-0000-0000-000000000002"],
                "created_at": "2026-11-20T10:00:00Z",
            },
        )

    sink = ListSink()
    app = create_app(
        make_settings(),
        okta_transport=httpx.MockTransport(okta),
        user_service_transport=httpx.MockTransport(user_service),
        exchange_sink=sink,
    )
    with TestClient(app) as client:
        response = client.post(
            "/invitationService",
            json={"email": "dr.patel@example.com", "tenant_code": "PATEL_OPHTHALMOLOGY"},
        )

    assert response.status_code == 202, response.text
    assert [r["request"]["url"].split("?")[0].rsplit("/", 1)[-1] for r in sink.records] == [
        "users",
        "activate",
    ]
    assert all(r["request_id"] for r in sink.records)  # the BFF request's correlation id
    text = json.dumps(sink.records)
    assert "SECRET-ACTIVATION" not in text
    assert "test-token" not in text  # the Okta admin token from make_settings
