"""End to end against REAL Azure Blob storage (opt-in): bff-customer starts the archive on boot.

The app is started with `OKTA_ARCHIVE_*` in the environment, as in a deployment. Inside the running
app, Okta clients built the way the service builds them (the Users API client, and a plain httpx
call such as the OIDC code makes) are mocked at the transport; the storage account is real.
Skipped unless E2E_ARCHIVE_ACCOUNT_URL and E2E_ARCHIVE_CONTAINER are set (auth: `az login`).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from typing import Any

import httpx
import pytest
import structlog
from fastapi.testclient import TestClient
from okta_client import OktaUsersApiClient

ACCOUNT = os.environ.get("E2E_ARCHIVE_ACCOUNT_URL", "")
CONTAINER = os.environ.get("E2E_ARCHIVE_CONTAINER", "")
pytestmark = pytest.mark.skipif(
    not (ACCOUNT and CONTAINER), reason="set E2E_ARCHIVE_ACCOUNT_URL and E2E_ARCHIVE_CONTAINER"
)


async def _read_and_delete(marker: str) -> list[tuple[str, Any, str, str]]:
    from azure.identity.aio import DefaultAzureCredential
    from azure.storage.blob.aio import ContainerClient

    cred = DefaultAzureCredential()
    found: list[tuple[str, Any, str, str]] = []
    async with ContainerClient(ACCOUNT, CONTAINER, credential=cred) as cc:
        async for blob in cc.list_blobs(name_starts_with="okta/"):
            if marker in blob.name:
                text = (await (await cc.download_blob(blob.name)).readall()).decode()
                found.append((blob.name, json.loads(text), str(blob.blob_tier), text))
        for name, *_ in found:
            await cc.delete_blob(name)
    await cred.close()
    return found


def test_bff_customer_archives_okta_calls_made_inside_the_running_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = "e2e-" + uuid.uuid4().hex[:8]
    monkeypatch.setenv("OKTA_ARCHIVE_ENABLED", "true")
    monkeypatch.setenv("OKTA_ARCHIVE_ACCOUNT_URL", ACCOUNT)
    monkeypatch.setenv("OKTA_ARCHIVE_CONTAINER", CONTAINER)
    monkeypatch.setenv("OKTA_ARCHIVE_EXTRA_HOSTS", "api.newvendor.test")
    monkeypatch.setenv("OKTA_ADMIN_ORG_URL", "https://e2e-org.example.com")
    monkeypatch.setenv("SERVICE_NAME", "bff-customer-e2e")

    from app.main import create_app

    def okta(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "00u1abcdefghijkl",
                "access_token": "SECRET-TOKEN",
                "status": "ACTIVE",
                "profile": {"email": "e2e.person@example.com", "firstName": "Eve"},
            },
        )

    async def calls() -> None:
        okta_client = OktaUsersApiClient.from_config(
            org_url="https://e2e-org.example.com",  # the admin org host: no pattern needed
            api_token="SSWS-TOP-SECRET",
            transport=httpx.MockTransport(okta),
        )
        await okta_client.get_user("00u1abcdefghijkl")  # like the passkey-replacement client
        async with httpx.AsyncClient(transport=httpx.MockTransport(okta)) as http:
            await http.post("https://e2e-org.example.com/oauth2/v1/token", data={"a": "b"})
            await http.get("https://api.newvendor.test/v1/things")  # a new API, no code change
            await http.get("https://unlisted.example/x")  # must not be stored
        await okta_client.aclose()

    with TestClient(create_app()) as client:  # boot starts the archive; exit drains it
        assert client.get("/health").status_code == 200
        structlog.contextvars.bind_contextvars(request_id=run)
        try:
            asyncio.run(calls())
        finally:
            structlog.contextvars.clear_contextvars()

    blobs = asyncio.run(_read_and_delete(run))
    hosts = sorted(b[1]["request"]["url"].split("/")[2] for b in blobs)
    assert hosts == ["api.newvendor.test", "e2e-org.example.com", "e2e-org.example.com"], hosts
    for _name, record, tier, text in blobs:
        assert tier.upper().endswith("COLD"), tier
        assert record["service"] == "bff-customer-e2e"
        assert "SECRET-TOKEN" not in text and "SSWS-TOP-SECRET" not in text
        assert "unlisted.example" not in text
        assert "e2e.person@example.com" not in text and "Eve" not in text  # PII masked
