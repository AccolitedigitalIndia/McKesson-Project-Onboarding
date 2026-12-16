"""Connecting to the Temporal server."""

from __future__ import annotations

import time

from mckesson_logging import get_logger
from temporalio.client import Client

from app.config import Settings

log = get_logger(__name__)


async def connect(settings: Settings) -> Client:
    """A client for the configured server and namespace. No TLS or API key yet: the local dev
    server needs none (deployed environments are phase 8)."""
    began = time.monotonic()
    client = await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
    log.info(
        "temporal_connected",
        namespace=settings.temporal_namespace,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return client
