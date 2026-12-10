"""The real Azure SDK against a fake Blob REST endpoint (no Azure account, no Docker).

A local HTTP server plays the storage account. `BlobExchangeArchive` uses the genuine
`azure.storage.blob.aio.ContainerClient`, so what is checked is what would go over the wire: the
`PUT`, the blob path, the Cold tier header, the content type and the stored JSON.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from azure.core.credentials import AzureSasCredential
from azure.storage.blob.aio import ContainerClient
from okta_client.blob_archive import BlobExchangeArchive
from okta_client.exchange_capture import install_exchange_capture, uninstall_exchange_capture

ACCOUNT = "devstoreaccount1"
CONTAINER = "okta-exchanges"


class FakeBlobService:
    """Accepts `Put Blob` like Azure does and keeps what it was sent."""

    def __init__(self, fail_with: int | None = None) -> None:
        self.puts: list[dict[str, Any]] = []
        self.fail_with = fail_with

    async def put_blob(self, request: web.Request) -> web.Response:
        body = await request.read()
        if self.fail_with:
            return web.Response(
                status=self.fail_with, headers={"x-ms-error-code": "ServerBusy"}, text="busy"
            )
        self.puts.append(
            {
                "path": request.match_info["blob"],
                "headers": dict(request.headers),
                "query": dict(request.query),
                "body": body,
            }
        )
        return web.Response(
            status=201,
            headers={
                "ETag": '"0x8DC0000000000"',
                "Last-Modified": "Mon, 07 Dec 2026 10:00:00 GMT",
                "x-ms-request-id": "00000000-0000-0000-0000-000000000000",
                "x-ms-version": request.headers.get("x-ms-version", ""),
                "x-ms-request-server-encrypted": "true",
            },
        )


@pytest.fixture
async def blob_service() -> AsyncIterator[tuple[FakeBlobService, str]]:
    service = FakeBlobService()
    app = web.Application()
    app.router.add_put(f"/{ACCOUNT}/{CONTAINER}/{{blob:.+}}", service.put_blob)
    server = TestServer(app)
    await server.start_server()
    try:
        yield service, f"http://127.0.0.1:{server.port}/{ACCOUNT}"
    finally:
        await server.close()
        uninstall_exchange_capture()


def _archive(account_url: str) -> BlobExchangeArchive:
    sdk_client = ContainerClient(
        account_url=account_url,
        container_name=CONTAINER,
        credential=AzureSasCredential("sv=2024-01-01&sig=test"),
        retry_total=0,  # the fake's failures should surface at once, not after back-off
    )
    return BlobExchangeArchive(
        account_url=account_url, container=CONTAINER, container_client=sdk_client
    )


async def test_a_call_to_okta_becomes_a_cold_json_blob_on_the_wire(
    blob_service: tuple[FakeBlobService, str],
) -> None:
    service, account_url = blob_service
    archive = _archive(account_url)
    archive.start()
    install_exchange_capture(archive, hosts=["*.okta.com"])

    handler = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"id": "00u1abcdefghijkl", "access_token": "SECRET"})
    )
    async with httpx.AsyncClient(transport=handler) as http:
        await http.get(
            "https://acme.okta.com/api/v1/users/dr.patel@example.com",
            headers={"Authorization": "SSWS top-secret"},
        )
    await archive.aclose()  # drains the queue

    assert archive.dropped == 0
    assert len(service.puts) == 1
    put = service.puts[0]
    assert put["path"].startswith("okta/") and put["path"].endswith(".json")
    assert put["headers"]["x-ms-access-tier"] == "Cold"
    assert put["headers"]["x-ms-blob-type"] == "BlockBlob"
    assert put["headers"]["x-ms-blob-content-type"] == "application/json"  # stored type
    assert put["headers"].get("If-None-Match") == "*"  # overwrite=False: never replace a blob

    record = json.loads(put["body"])
    assert record["request"]["url"] == "https://acme.okta.com/api/v1/users/{login}"
    assert record["response"]["status_code"] == 200
    wire = put["body"].decode()
    for secret in ("dr.patel@example.com", "top-secret", "SECRET"):
        assert secret not in wire


async def test_storage_throttling_is_counted_not_raised(
    blob_service: tuple[FakeBlobService, str],
) -> None:
    service, account_url = blob_service
    service.fail_with = 503  # Azure says ServerBusy
    archive = _archive(account_url)
    archive.start()
    archive.submit({"time": "2026-12-07T10:00:00+00:00", "request_id": "r1"})
    await archive.aclose()

    assert service.puts == []
    assert archive.dropped == 1  # lost, but nothing was raised into the caller


async def test_unreachable_storage_never_blocks_the_caller() -> None:
    archive = _archive("http://127.0.0.1:9/" + ACCOUNT)  # nothing listens here
    archive.start()
    install_exchange_capture(archive, hosts=["*.okta.com"])
    try:
        handler = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
        async with httpx.AsyncClient(transport=handler) as http:
            response = await asyncio.wait_for(http.get("https://acme.okta.com/x"), timeout=2)
        assert response.status_code == 200  # the Okta call itself is unaffected
    finally:
        await archive.aclose()
        uninstall_exchange_capture()
    assert archive.dropped == 1
