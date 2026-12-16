"""Third-party API logs to Azure Blob cold storage (ADR-0010 D8)."""

from integration_storage.setup import start_integration_archive_from_env
from integration_storage.sink import BlobExchangeSink, blob_name

__all__ = ["BlobExchangeSink", "blob_name", "start_integration_archive_from_env"]
