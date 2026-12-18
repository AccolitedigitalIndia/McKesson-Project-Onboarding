"""The sink that writes each exchange record of ``integration_core`` to Azure Blob storage.

``HttpTransport`` calls ``record()`` once per attempt, with the secrets already removed and the
bodies redacted and capped (``integration_core.exchange``). Records go on a bounded queue and one
background task uploads them, so a vendor call never waits for storage and never fails because of
it. If storage is slow or down the queue fills and further records are dropped
(``integration_archive_dropped``); an upload that fails is logged
(``integration_archive_write_failed``) and skipped. Every lost record is counted in ``dropped``
and each warning carries ``dropped_total``, so the loss can be measured.

What is stored and where is ``AuditConfig`` (``INTEGRATION_AUDIT_*``): the container and the
path prefix. Blobs are written to the account's default (hot) tier; when they move to a colder
tier and when they are deleted is the storage lifecycle rule in Terraform, not the app.

Auth is ``DefaultAzureCredential`` (workload identity on AKS, ``az login`` locally); no keys or
connection strings. The identity needs ``Storage Blob Data Contributor`` on the container.

Logs carry counts and the error class only: never a URL, a body or the SDK's message (it can hold
the account URL and request headers).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Protocol, cast

from integration_core import AuditConfig, ExchangeRecord
from mckesson_logging import get_logger

log = get_logger(__name__)

SCHEMA_VERSION = 1
_DRAIN_TIMEOUT_SECONDS = 10.0


class BlobContainer(Protocol):
    """The part of ``ContainerClient`` this module uses (so tests can fake it)."""

    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> Any: ...

    async def close(self) -> None: ...


def _safe(text: str | None, fallback: str) -> str:
    """A blob-name segment. Ids are UUIDs or trace ids, but keep the name safe whatever came in."""
    cleaned = "".join(c for c in (text or "") if c.isalnum() or c in "-.")[:64].strip(".")
    return cleaned or fallback


def blob_name(config: AuditConfig, record: ExchangeRecord, at: datetime) -> str:
    """``{prefix}/{yyyy}/{MM}/{dd}/{adapter}/{operation}/{request id}-{random}-{attempt}.json``."""
    ident = f"{_safe(record.request_id, 'no-request')}-{uuid.uuid4().hex[:8]}"
    path: str = config.blob_path(
        _safe(record.adapter, "adapter"),
        _safe(record.operation, "operation"),
        ident,
        record.attempt,
        at,
    )
    return path


def _document(record: ExchangeRecord, at: datetime) -> bytes:
    body = {"schema_version": SCHEMA_VERSION, "time": at.isoformat(), **dataclasses.asdict(record)}
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


class BlobExchangeSink:
    """Implements ``integration_core.ExchangeSink``."""

    def __init__(
        self,
        config: AuditConfig,
        *,
        queue_size: int = 1000,
        container_client: BlobContainer | None = None,
    ) -> None:
        self._config = config
        self._queue: asyncio.Queue[tuple[ExchangeRecord, datetime]] = asyncio.Queue(
            maxsize=queue_size
        )
        self._container = container_client
        self._credential: Any = None
        self._worker: asyncio.Task[None] | None = None
        self._dropped = 0  # records lost so far: a full queue, a failed upload, a shutdown timeout
        self._pending = 0  # records accepted and not yet uploaded or given up on

    @property
    def dropped(self) -> int:
        """How many records have been lost so far, for any reason."""
        return self._dropped

    def start(self) -> None:
        """Open the storage client and start the uploader. Call from inside the running loop."""
        if self._container is None:
            # imported here so the package can be imported (and the sink faked) without the SDK
            from azure.identity.aio import DefaultAzureCredential
            from azure.storage.blob.aio import ContainerClient

            self._credential = DefaultAzureCredential()
            self._container = cast(
                BlobContainer,
                ContainerClient(
                    account_url=self._config.account_url,
                    container_name=self._config.container,
                    credential=self._credential,
                ),
            )
        self._worker = asyncio.create_task(self._run(), name="integration-archive-uploader")
        log.info(
            "integration_archive_started",
            container=self._config.container,
        )

    async def record(self, record: ExchangeRecord) -> None:
        """Queue the record. Never blocks and never raises."""
        try:
            self._queue.put_nowait((record, datetime.now(UTC)))
        except asyncio.QueueFull:
            self._dropped += 1
            log.warning(
                "integration_archive_dropped", reason="queue_full", dropped_total=self._dropped
            )
        else:
            self._pending += 1

    async def _run(self) -> None:
        container = self._container
        if container is None:
            raise RuntimeError("the archive sink was not started")
        while True:
            record, at = await self._queue.get()
            try:
                # inside the try: a missing SDK loses this record and is logged, it does not end
                # the uploader
                from azure.storage.blob import ContentSettings

                await container.upload_blob(
                    blob_name(self._config, record, at),
                    _document(record, at),
                    overwrite=False,
                    content_settings=ContentSettings(content_type="application/json"),
                )
            except Exception as exc:  # noqa: BLE001 - the uploader must outlive any one record
                # Class name only: SDK messages can include the account URL and request headers.
                self._dropped += 1
                log.warning(
                    "integration_archive_write_failed",
                    error_class=type(exc).__name__,
                    dropped_total=self._dropped,
                )
            finally:
                self._pending -= 1
                self._queue.task_done()

    async def aclose(self) -> None:
        """Upload what is queued (up to a timeout), then stop and close the storage client."""
        if self._worker is not None:
            try:
                await asyncio.wait_for(self._queue.join(), timeout=_DRAIN_TIMEOUT_SECONDS)
            except TimeoutError:
                # What is queued, plus the one being uploaded, will not be written.
                self._dropped += self._pending
                log.warning(
                    "integration_archive_dropped",
                    reason="shutdown_timeout",
                    pending=self._pending,
                    dropped_total=self._dropped,
                )
            self._worker.cancel()
            with suppress(asyncio.CancelledError):
                await self._worker
        if self._container is not None:
            await self._container.close()
        if self._credential is not None:
            await self._credential.close()
        log.info("integration_archive_stopped", dropped_total=self._dropped)
