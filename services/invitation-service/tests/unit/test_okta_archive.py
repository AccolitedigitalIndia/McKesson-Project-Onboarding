"""Cold-storage archive of Okta exchanges: blob writes, failure isolation, config, end to end."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import structlog
import structlog.testing
from app.config import Settings
from app.main import create_app
from azure.core.exceptions import ServiceRequestError
from azure.storage.blob import StandardBlobTier
from fastapi.testclient import TestClient
from okta_client.blob_archive import BlobExchangeArchive, blob_name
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


def test_blob_name_uses_the_records_own_call_time() -> None:
    later = datetime(2026, 12, 1, 23, 59, 59, 999000, tzinfo=UTC)
    name = blob_name({"request_id": "r1", "time": "2026-11-23T09:05:07.123+00:00"}, later)
    assert name.startswith("okta/2026/11/23/090507123-r1-")
    naive = blob_name({"request_id": "r1", "time": "2026-11-23T09:05:07.123"}, later)
    assert naive.startswith("okta/2026/11/23/090507123-r1-")
    other_zone = blob_name({"time": "2026-11-23T01:30:00.000-05:00"}, later)
    assert other_zone.startswith("okta/2026/11/23/063000000-no-request-")  # stored as UTC


@pytest.mark.parametrize("bad", [None, "", "garbage", 123, "2026-13-45T99:00:00"])
def test_blob_name_falls_back_when_time_is_missing_or_bad(bad: Any) -> None:
    now = datetime(2026, 11, 23, 9, 5, 7, 123456, tzinfo=UTC)
    record = {"request_id": "r1"} if bad is None else {"request_id": "r1", "time": bad}
    assert blob_name(record, now).startswith("okta/2026/11/23/090507123-r1-")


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


async def test_the_drop_counter_counts_a_full_queue() -> None:
    archive = _archive(FakeContainer(), queue_size=1)  # not started: nothing drains the queue
    for n in range(3):
        archive.submit({"n": n})
    assert archive.dropped == 2


async def test_the_drop_counter_counts_failed_uploads() -> None:
    archive = _archive(FakeContainer(fail=True))
    archive.start()
    archive.submit({"n": 1})
    archive.submit({"n": 2})
    await archive.aclose()
    assert archive.dropped == 2


async def test_nothing_is_counted_as_dropped_when_everything_uploads() -> None:
    container = FakeContainer()
    archive = _archive(container)
    archive.start()
    archive.submit({"n": 1})
    await archive.aclose()
    assert len(container.blobs) == 1
    assert archive.dropped == 0


async def test_the_drop_counter_counts_records_left_at_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StuckContainer(FakeContainer):
        async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
            await asyncio.sleep(3600)

    monkeypatch.setattr("okta_client.blob_archive._DRAIN_TIMEOUT_SECONDS", 0.05)
    archive = _archive(StuckContainer())
    archive.start()
    for n in range(3):
        archive.submit({"n": n})
    await archive.aclose()
    assert archive.dropped == 3  # one in flight, two still queued


async def test_a_warning_reports_the_running_drop_total() -> None:
    archive = _archive(FakeContainer(), queue_size=1)
    with structlog.testing.capture_logs() as logs:  # the events, whatever the renderer is
        for n in range(3):
            archive.submit({"n": n})
    dropped = [e for e in logs if e["event"] == "okta_archive_dropped"]
    assert [(e["reason"], e["dropped_total"]) for e in dropped] == [
        ("queue_full", 1),
        ("queue_full", 2),
    ]


def test_enabling_the_archive_requires_a_container(make_settings: SettingsFactory) -> None:
    url = "https://x.blob.core.windows.net"
    for missing in (None, "", "   "):
        with pytest.raises(ValidationError, match="OKTA_ARCHIVE_CONTAINER"):
            make_settings(
                okta_archive_enabled=True,
                okta_archive_account_url=url,
                okta_archive_container=missing,
            )
    ok = make_settings(
        okta_archive_enabled=True, okta_archive_account_url=url, okta_archive_container=" audit "
    )
    assert ok.okta_archive_container == "audit"


def test_the_archive_needs_no_container_while_it_is_off(make_settings: SettingsFactory) -> None:
    off = make_settings()
    assert off.okta_archive_enabled is False
    assert off.okta_archive_container is None


def test_enabling_the_archive_requires_an_https_account_url(
    make_settings: SettingsFactory,
) -> None:
    with pytest.raises(ValidationError, match="OKTA_ARCHIVE_ACCOUNT_URL"):
        make_settings(okta_archive_enabled=True)
    with pytest.raises(ValidationError, match="OKTA_ARCHIVE_ACCOUNT_URL"):
        make_settings(okta_archive_enabled=True, okta_archive_account_url="http://x")
    ok = make_settings(
        okta_archive_enabled=True,
        okta_archive_account_url="https://x.blob/",
        okta_archive_container="okta-exchanges",
    )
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


def test_enabled_archive_captures_any_call_to_okta_or_a_listed_host(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the archive on, a call by ANY httpx client to Okta's host or a listed host is stored,
    with no change to the code that makes it; an unlisted host is not."""
    container = FakeContainer()

    class FakeCredential:
        async def close(self) -> None: ...

    monkeypatch.setattr("okta_client.blob_archive.DefaultAzureCredential", FakeCredential)
    monkeypatch.setattr("okta_client.blob_archive.ContainerClient", lambda **kw: container)
    app = create_app(
        make_settings(
            okta_archive_enabled=True,
            okta_archive_account_url="https://x.blob.core.windows.net",
            okta_archive_container="okta-exchanges",
            okta_archive_extra_hosts="api.newvendor.test",
        ),
        okta_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
    )
    original_send = httpx.Client.send
    with TestClient(app):
        assert httpx.Client.send is not original_send  # capture is on
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as http:
            http.get("https://okta.test/api/v1/users/me")  # the org host, no pattern needed
            http.get("https://api.newvendor.test/v1/things")  # a new API, added by setting only
            http.get("https://unlisted.example/x")
    assert httpx.Client.send is original_send  # restored on shutdown
    urls = sorted(b[1]["request"]["url"] for b in container.blobs)
    assert urls == ["https://api.newvendor.test/v1/things", "https://okta.test/api/v1/users/me"]
