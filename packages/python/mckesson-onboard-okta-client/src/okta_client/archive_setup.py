"""One call that turns the cold-storage archive on for a whole service.

    archive = start_exchange_archive_from_env()      # in the service's startup; None when off
    ...
    await archive.aclose()                           # in its shutdown, if archive is not None

That is all a service does. From then on every `httpx` call to Okta, and to any host named in
`OKTA_ARCHIVE_EXTRA_HOSTS`, is archived (see `exchange_capture`), whichever client makes it. A new
API is covered by adding its host to that setting; no code changes. A new service adds the two
lines above (plus the `archive` extra of this package).

Settings (all environment variables, the same in every service):

  OKTA_ARCHIVE_ENABLED       true to turn it on (default false: nothing is stored)
  OKTA_ARCHIVE_ACCOUNT_URL   https://<account>.blob.core.windows.net  (required when enabled)
  OKTA_ARCHIVE_CONTAINER     the container to write to (required when enabled; no default)
  OKTA_ARCHIVE_BLOB_TIER     Hot | Cool | Cold (default Cold)
  OKTA_ARCHIVE_QUEUE_SIZE    records held while uploading (default 1000)
  OKTA_ARCHIVE_MASK_PII      mask emails, names, phones in stored bodies (default true)
  OKTA_ARCHIVE_EXTRA_HOSTS   more hosts to archive, comma-separated, `*` allowed
  OKTA_ORG_URL / OKTA_ADMIN_ORG_URL / OKTA_ISSUER   their hosts are archived automatically
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from typing import Protocol
from urllib.parse import urlsplit

import structlog

from okta_client.exchange_archive import ExchangeSink
from okta_client.exchange_capture import (
    DEFAULT_HOST_PATTERNS,
    install_exchange_capture,
    parse_host_patterns,
    uninstall_exchange_capture,
)
from okta_client.redaction import set_pii_masking

log = structlog.get_logger(__name__)

_TIERS = ("Hot", "Cool", "Cold")
_ORG_URL_VARIABLES = ("OKTA_ORG_URL", "OKTA_ADMIN_ORG_URL", "OKTA_ISSUER")


class ArchiveConfigError(ValueError):
    """The archive is switched on but its settings are missing or invalid."""


class ExchangeArchiveHandle:
    """The running archive. Call `aclose()` at shutdown: it stops capture, then drains the queue."""

    def __init__(self, sink: ExchangeSink, closer: _Closer) -> None:
        self.sink = sink
        self._closer = closer

    async def aclose(self) -> None:
        uninstall_exchange_capture()
        await self._closer.aclose()


class _Closer(Protocol):
    async def aclose(self) -> None: ...


def _host(url: str) -> str | None:
    return urlsplit(url.strip()).hostname or None


def archive_hosts(env: Mapping[str, str], extra: Iterable[str] = ()) -> list[str]:
    """Okta's domains, the hosts of the configured org URLs, then the extra hosts."""
    hosts = [*DEFAULT_HOST_PATTERNS]
    for name in _ORG_URL_VARIABLES:
        host = _host(env.get(name, ""))
        if host:
            hosts.append(host)
    hosts += parse_host_patterns(env.get("OKTA_ARCHIVE_EXTRA_HOSTS"))
    hosts += [h for h in extra if h]
    return hosts


def start_exchange_archive(
    *,
    account_url: str,
    container: str,
    hosts: Iterable[str],
    tier: str = "Cold",
    queue_size: int = 1000,
    mask_pii: bool = True,
) -> ExchangeArchiveHandle:
    """Start the uploader and the capture hook. Call from inside the running event loop."""
    set_pii_masking(mask_pii)
    from okta_client.blob_archive import BlobExchangeArchive  # azure is needed only from here on

    archive = BlobExchangeArchive(
        account_url=account_url, container=container, tier=tier, queue_size=queue_size
    )
    archive.start()
    install_exchange_capture(archive, hosts=hosts)
    log.info("okta_archive_enabled", container=container, tier=tier)
    return ExchangeArchiveHandle(archive, archive)


def start_exchange_archive_from_env(
    env: Mapping[str, str] | None = None,
) -> ExchangeArchiveHandle | None:
    """Start the archive from `OKTA_ARCHIVE_*`; None when it is not enabled.

    Raises `ArchiveConfigError` when it is enabled but the account URL or container is missing,
    so a service refuses to boot rather than silently archive nothing.
    """
    env = os.environ if env is None else env
    if env.get("OKTA_ARCHIVE_ENABLED", "").strip().lower() not in ("1", "true", "yes", "on"):
        return None
    account_url = env.get("OKTA_ARCHIVE_ACCOUNT_URL", "").strip().rstrip("/")
    if not account_url.startswith("https://"):
        raise ArchiveConfigError("OKTA_ARCHIVE_ACCOUNT_URL must be an https:// URL")
    container = env.get("OKTA_ARCHIVE_CONTAINER", "").strip()
    if not container:
        raise ArchiveConfigError("OKTA_ARCHIVE_CONTAINER must be set when the archive is enabled")
    tier = env.get("OKTA_ARCHIVE_BLOB_TIER", "").strip() or "Cold"
    if tier not in _TIERS:
        raise ArchiveConfigError(f"OKTA_ARCHIVE_BLOB_TIER must be one of {', '.join(_TIERS)}")
    try:
        queue_size = int(env.get("OKTA_ARCHIVE_QUEUE_SIZE", "").strip() or 1000)
    except ValueError as exc:
        raise ArchiveConfigError("OKTA_ARCHIVE_QUEUE_SIZE must be a whole number") from exc
    if queue_size <= 0:
        raise ArchiveConfigError("OKTA_ARCHIVE_QUEUE_SIZE must be greater than 0")
    return start_exchange_archive(
        account_url=account_url,
        container=container,
        tier=tier,
        queue_size=queue_size,
        mask_pii=env.get("OKTA_ARCHIVE_MASK_PII", "").strip().lower()
        not in ("0", "false", "no", "off"),
        hosts=archive_hosts(env),
    )
