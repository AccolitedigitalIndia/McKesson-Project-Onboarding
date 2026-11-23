"""Writes each Okta request/response record to Azure Blob (cold) storage.

The Okta client calls `submit()` (sync, never blocks) for every Okta call. Records go on a bounded
queue and one background task uploads them, so an invitation never waits for storage and never
fails because of it. If storage is slow or down the queue fills and further records are dropped
(`okta_archive_dropped`); an upload that fails is logged (`okta_archive_write_failed`) and skipped.
There is no retry beyond the SDK's own.

Auth is `DefaultAzureCredential` (managed identity / workload identity on AKS, `az login` locally);
there are no keys or connection strings. The identity needs `Storage Blob Data Contributor` on the
container. Blob names: `okta/{yyyy}/{MM}/{dd}/{HHmmssSSS}-{request_id}-{random}.json`.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Protocol, cast

from azure.core.exceptions import AzureError
from azure.identity.aio import DefaultAzureCredential
from azure.storage.blob import ContentSettings, StandardBlobTier
from azure.storage.blob.aio import ContainerClient
from onboard_logging import get_logger

log = get_logger(__name__)

_DRAIN_TIMEOUT_SECONDS = 10.0


class BlobContainer(Protocol):
    """The part of `ContainerClient` this module uses (so tests can fake it)."""

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> Any: ...

    async def close(self) -> None: ...


def blob_name(record: dict[str, Any], now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    request_id = str(record.get("request_id") or "no-request")
    # request ids are UUIDs / trace ids; keep the blob name safe whatever a caller sent
    safe = "".join(c for c in request_id if c.isalnum() or c == "-")[:64] or "no-request"
    clock = f"{now:%H%M%S}{now.microsecond // 1000:03d}"
    return f"okta/{now:%Y/%m/%d}/{clock}-{safe}-{uuid.uuid4().hex[:8]}.json"


class BlobExchangeArchive:
    def __init__(
        self,
        *,
        account_url: str,
        container: str,
        tier: str = "Cold",
        queue_size: int = 1000,
        container_client: BlobContainer | None = None,
    ) -> None:
        self._account_url = account_url
        self._container_name = container
        self._tier = StandardBlobTier(tier)
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=queue_size)
        self._container = container_client
        self._credential: DefaultAzureCredential | None = None
        self._worker: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Open the storage client and start the uploader. Call from inside the running loop."""
        if self._container is None:
            self._credential = DefaultAzureCredential()
            self._container = cast(
                BlobContainer,
                ContainerClient(
                    account_url=self._account_url,
                    container_name=self._container_name,
                    credential=self._credential,
                ),
            )
        self._worker = asyncio.create_task(self._run(), name="okta-archive-uploader")

    def submit(self, record: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            log.warning("okta_archive_dropped", reason="queue_full")

    async def _run(self) -> None:
        assert self._container is not None  # noqa: S101 - set by start()
        while True:
            record = await self._queue.get()
            try:
                await self._container.upload_blob(
                    blob_name(record),
                    json.dumps(record, ensure_ascii=False).encode("utf-8"),
                    overwrite=False,
                    standard_blob_tier=self._tier,
                    content_settings=ContentSettings(content_type="application/json"),
                )
            except (AzureError, OSError) as exc:
                # Class name only: SDK messages can include the account URL and request headers.
                log.warning("okta_archive_write_failed", error=type(exc).__name__)
            except Exception as exc:  # noqa: BLE001 - the uploader must outlive any one record
                log.warning("okta_archive_write_failed", error=type(exc).__name__)
            finally:
                self._queue.task_done()

    async def aclose(self) -> None:
        """Upload what is queued (up to a timeout), then stop and close the storage client."""
        if self._worker is not None:
            try:
                await asyncio.wait_for(self._queue.join(), timeout=_DRAIN_TIMEOUT_SECONDS)
            except TimeoutError:
                log.warning(
                    "okta_archive_dropped", reason="shutdown_timeout", pending=self._queue.qsize()
                )
            self._worker.cancel()
            with suppress(asyncio.CancelledError):
                await self._worker
        if self._container is not None:
            await self._container.close()
        if self._credential is not None:
            await self._credential.close()
