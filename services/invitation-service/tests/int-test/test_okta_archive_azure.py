"""End to end against REAL Azure Blob storage (opt-in).

Runs the whole invitation-service (lifespan, routes, Okta client, archive) with the archive switched
on through its normal settings. Okta and the user-service are mocked; the storage account is real.
Skipped unless these are set (auth is `az login` / managed identity, never a key):

    E2E_ARCHIVE_ACCOUNT_URL=https://<account>.blob.core.windows.net
    E2E_ARCHIVE_CONTAINER=<an existing container>

Every blob the test writes is found by its request id and deleted afterwards.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from typing import Any

import httpx
import pytest
from app.main import create_app
from fastapi.testclient import TestClient

from tests.conftest import SettingsFactory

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


def test_an_invitation_is_archived_to_real_cold_storage(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SERVICE_NAME", "invitation-service-e2e")

    def okta(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lifecycle/activate"):
            return httpx.Response(200, json={"activationToken": "SECRET-ACTIVATION"})
        return httpx.Response(200, json={"id": "00u1abcdefghijkl", "status": "STAGED"})

    def user_service(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(
            201 if request.method == "POST" else 200,
            json={
                "uid": "00000000-0000-0000-0000-0000000000aa",
                "email": "e2e.patel@example.com",
                "display_name": "E2E Patel",
                "status": "invited",
                "tenant_uids": ["00000000-0000-0000-0000-000000000002"],
                "created_at": "2026-11-20T10:00:00Z",
            },
        )

    app = create_app(
        make_settings(
            okta_archive_enabled=True,
            okta_archive_account_url=ACCOUNT,
            okta_archive_container=CONTAINER,
        ),
        okta_transport=httpx.MockTransport(okta),
        user_service_transport=httpx.MockTransport(user_service),
    )
    request_id = "e2e-" + uuid.uuid4().hex[:8]
    with TestClient(app) as client:  # leaving the block drains the archive queue to Azure
        response = client.post(
            "/invitationService",
            json={"email": "e2e.patel@example.com", "tenant_code": "PATEL_OPHTHALMOLOGY"},
            headers={"x-request-id": request_id},
        )
    assert response.status_code == 202, response.text  # accepted: no uid is returned

    blobs = asyncio.run(_read_and_delete(request_id))
    steps = sorted(b[1]["request"]["url"].split("?")[0].rsplit("/", 1)[-1] for b in blobs)
    assert steps == ["activate", "users"], steps  # create user, then activate: one blob each
    for name, record, tier, text in blobs:
        assert name.startswith("okta/") and request_id in name
        assert tier.upper().endswith("COLD"), tier
        assert record["service"] == "invitation-service-e2e"
        assert record["request_id"] == request_id
        assert "SECRET-ACTIVATION" not in text
        assert "e2e.patel@example.com" not in text and "E2E Patel" not in text  # PII masked
        assert "test-token" not in text  # the Okta admin token from make_settings
