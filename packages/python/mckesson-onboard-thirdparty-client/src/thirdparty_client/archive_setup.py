"""Turns the archive on for a whole service from environment variables.

    handle = await start_archive_from_env()   # in the service's startup; None when off
    ...
    await handle.aclose()                     # in its shutdown, if handle is not None

  THIRDPARTY_ARCHIVE_BACKEND      off (default) | local | azure
  THIRDPARTY_ARCHIVE_LOCAL_DIR    folder for `local` (default ./logs/thirdparty-archive)
  THIRDPARTY_ARCHIVE_ACCOUNT_URL  https://<account>.blob.core.windows.net  (azure, required)
  THIRDPARTY_ARCHIVE_CONTAINER    the container to write to (azure, required; no default)
  THIRDPARTY_ARCHIVE_BLOB_TIER    Hot | Cool | Cold (default Cold)
  THIRDPARTY_ARCHIVE_QUEUE_SIZE   records held while uploading (default 1000)

A bad setting raises `ArchiveConfigError`, so a service refuses to boot rather than archive nothing.
`local` is development only: it is refused unless ENVIRONMENT is `local` (an unset ENVIRONMENT
counts as production, as everywhere in this repo).
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from mckesson_logging import get_logger

from thirdparty_client.archive import ExchangeSink
from thirdparty_client.errors import ArchiveConfigError
from thirdparty_client.sinks import LocalFileSink

log = get_logger(__name__)

_BACKENDS = ("off", "local", "azure")
_TIERS = ("Hot", "Cool", "Cold")
_LOCAL_ENVIRONMENTS = ("local", "test")
_DEFAULT_LOCAL_DIR = "logs/thirdparty-archive"


class ArchiveHandle:
    """The running archive: `sink` goes to the executor, `aclose()` drains it at shutdown."""

    def __init__(
        self, sink: ExchangeSink, closer: Callable[[], Awaitable[None]] | None = None
    ) -> None:
        self.sink = sink
        self._closer = closer

    async def aclose(self) -> None:
        if self._closer is not None:
            await self._closer()


def _setting(env: Mapping[str, str], name: str) -> str:
    return env.get(name, "").strip()


async def start_archive_from_env(env: Mapping[str, str] | None = None) -> ArchiveHandle | None:
    """Start the archive named by `THIRDPARTY_ARCHIVE_*`; None when it is off. Call from inside the
    running event loop (the azure uploader is a task on it)."""
    env = os.environ if env is None else env
    backend = _setting(env, "THIRDPARTY_ARCHIVE_BACKEND").lower() or "off"
    if backend not in _BACKENDS:
        raise ArchiveConfigError(
            f"THIRDPARTY_ARCHIVE_BACKEND must be one of {', '.join(_BACKENDS)}"
        )
    if backend == "off":
        return None
    if backend == "local":
        return _start_local(env)
    return _start_azure(env)


def _start_local(env: Mapping[str, str]) -> ArchiveHandle:
    if _setting(env, "ENVIRONMENT").lower() not in _LOCAL_ENVIRONMENTS:
        raise ArchiveConfigError(
            "THIRDPARTY_ARCHIVE_BACKEND=local is for ENVIRONMENT=local only: "
            "a pod's disk is not an audit store"
        )
    root = Path(_setting(env, "THIRDPARTY_ARCHIVE_LOCAL_DIR") or _DEFAULT_LOCAL_DIR)
    root.mkdir(parents=True, exist_ok=True)
    log.info("thirdparty_archive_enabled", backend="local")
    return ArchiveHandle(LocalFileSink(root))


def _start_azure(env: Mapping[str, str]) -> ArchiveHandle:
    account_url = _setting(env, "THIRDPARTY_ARCHIVE_ACCOUNT_URL").rstrip("/")
    if not account_url.startswith("https://"):
        raise ArchiveConfigError("THIRDPARTY_ARCHIVE_ACCOUNT_URL must be an https:// URL")
    container = _setting(env, "THIRDPARTY_ARCHIVE_CONTAINER")
    if not container:
        raise ArchiveConfigError("THIRDPARTY_ARCHIVE_CONTAINER must be set for the azure backend")
    tier = _setting(env, "THIRDPARTY_ARCHIVE_BLOB_TIER") or "Cold"
    if tier not in _TIERS:
        raise ArchiveConfigError(f"THIRDPARTY_ARCHIVE_BLOB_TIER must be one of {', '.join(_TIERS)}")
    try:
        queue_size = int(_setting(env, "THIRDPARTY_ARCHIVE_QUEUE_SIZE") or 1000)
    except ValueError:
        raise ArchiveConfigError("THIRDPARTY_ARCHIVE_QUEUE_SIZE must be a whole number") from None
    if queue_size <= 0:
        raise ArchiveConfigError("THIRDPARTY_ARCHIVE_QUEUE_SIZE must be greater than 0")

    from thirdparty_client.blob import ThirdPartyBlobArchive  # the Azure SDK is needed from here

    archive = ThirdPartyBlobArchive(
        account_url=account_url, container=container, tier=tier, queue_size=queue_size
    )
    archive.start()
    log.info("thirdparty_archive_enabled", backend="azure", container=container, tier=tier)
    return ArchiveHandle(archive, archive.aclose)
