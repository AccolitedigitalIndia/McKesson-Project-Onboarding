"""The Azure Blob (cold storage) sink: `okta_client`'s adapter under this package's names.

All the behaviour is the Okta archive's, and tested there: a bounded queue and one uploader task so
a call never waits for storage and never fails because of it, records dropped (and counted) when
the queue is full or an upload fails, `DefaultAzureCredential` (no keys), `Storage Blob Data
Contributor` needed on the container. This subclass only changes the blob name and the log events.

Needs the `archive` extra of `okta-client` (azure-storage-blob, azure-identity, aiohttp); import
this module only when the azure backend is on.
"""

from __future__ import annotations

from typing import Any

from okta_client.blob_archive import BlobExchangeArchive

from thirdparty_client.sinks import blob_path


class ThirdPartyBlobArchive(BlobExchangeArchive):
    EVENT_PREFIX = "thirdparty_archive"
    WORKER_NAME = "thirdparty-archive-uploader"

    def blob_name_for(self, record: dict[str, Any]) -> str:
        return blob_path(record)
