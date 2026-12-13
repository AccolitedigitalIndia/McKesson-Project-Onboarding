"""archive_setup: one call per service turns the cold-storage archive on from the environment."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from okta_client.archive_setup import (
    ArchiveConfigError,
    archive_hosts,
    start_exchange_archive_from_env,
)

ON = {
    "OKTA_ARCHIVE_ENABLED": "true",
    "OKTA_ARCHIVE_ACCOUNT_URL": "https://acct.blob.core.windows.net/",
    "OKTA_ARCHIVE_CONTAINER": "exchanges",
}


def test_off_by_default() -> None:
    assert start_exchange_archive_from_env({}) is None
    assert start_exchange_archive_from_env({"OKTA_ARCHIVE_ENABLED": "false"}) is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"OKTA_ARCHIVE_ACCOUNT_URL": "http://x"}, "ACCOUNT_URL"),
        ({"OKTA_ARCHIVE_ACCOUNT_URL": ""}, "ACCOUNT_URL"),
        ({"OKTA_ARCHIVE_CONTAINER": "  "}, "CONTAINER"),
        ({"OKTA_ARCHIVE_BLOB_TIER": "Archive"}, "BLOB_TIER"),
        ({"OKTA_ARCHIVE_QUEUE_SIZE": "abc"}, "QUEUE_SIZE"),
        ({"OKTA_ARCHIVE_QUEUE_SIZE": "0"}, "QUEUE_SIZE"),
    ],
)
def test_enabled_but_misconfigured_refuses_to_start(change: dict[str, str], message: str) -> None:
    with pytest.raises(ArchiveConfigError, match=message):
        start_exchange_archive_from_env({**ON, **change})


def test_hosts_are_okta_domains_the_org_urls_and_the_extras() -> None:
    hosts = archive_hosts(
        {
            "OKTA_ORG_URL": "https://login.mckesson.example/",
            "OKTA_ADMIN_ORG_URL": "https://admin.example/x",
            "OKTA_ARCHIVE_EXTRA_HOSTS": "API.New.test, *.other.test",
        },
        extra=["more.test"],
    )
    assert "*.okta.com" in hosts
    assert {"login.mckesson.example", "admin.example", "api.new.test", "*.other.test"} <= set(hosts)
    assert hosts[-1] == "more.test"


async def test_enabled_archives_a_call_made_by_any_client(monkeypatch: pytest.MonkeyPatch) -> None:
    uploaded: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    class FakeContainer:
        async def upload_blob(self, name: str, data: bytes, **kw: Any) -> None:
            uploaded.append((name, json.loads(data), kw))

        async def close(self) -> None: ...

    class FakeCredential:
        async def close(self) -> None: ...

    monkeypatch.setattr("okta_client.blob_archive.DefaultAzureCredential", FakeCredential)
    monkeypatch.setattr("okta_client.blob_archive.ContainerClient", lambda **kw: FakeContainer())
    monkeypatch.setenv("SERVICE_NAME", "bff-customer")

    handle = start_exchange_archive_from_env(
        {**ON, "OKTA_ADMIN_ORG_URL": "https://org.example", "OKTA_ARCHIVE_EXTRA_HOSTS": "a.test"}
    )
    assert handle is not None
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as c:
        await c.get("https://org.example/api/v1/users/me")
        await c.get("https://a.test/things")
        await c.get("https://elsewhere.test/x")
    await asyncio.sleep(0)
    await handle.aclose()

    assert sorted(b["request"]["url"] for _, b, _ in uploaded) == [
        "https://a.test/things",
        "https://org.example/api/v1/users/me",
    ]
    assert {b["service"] for _, b, _ in uploaded} == {"bff-customer"}
    assert uploaded[0][2]["standard_blob_tier"].value == "Cold"
    # capture is removed on close: a later call is not archived
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as c:
        await c.get("https://org.example/after")
    assert len(uploaded) == 2


def test_pii_masking_is_on_unless_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from okta_client import redaction

    started: list[bool] = []
    monkeypatch.setattr(
        "okta_client.archive_setup.start_exchange_archive",
        lambda **kw: started.append(kw["mask_pii"]),
    )
    start_exchange_archive_from_env(ON)
    start_exchange_archive_from_env({**ON, "OKTA_ARCHIVE_MASK_PII": "false"})
    start_exchange_archive_from_env({**ON, "OKTA_ARCHIVE_MASK_PII": "true"})
    assert started == [True, False, True]
    redaction.set_pii_masking(True)
