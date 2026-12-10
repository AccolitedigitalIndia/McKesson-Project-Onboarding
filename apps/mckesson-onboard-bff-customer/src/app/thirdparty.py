"""The third-party executor (NPI Registry today) for this BFF.

Built once at start-up in `main.lifespan`, kept on `app.state`, and read by a workflow action or a
route through `get_thirdparty_executor`. This module adds no route: whoever calls the executor from
a route declares that route's permission (ADR-0007).

The archive of every exchange is `THIRDPARTY_ARCHIVE_*` (see `thirdparty_client.archive_setup`):
off by default, a local folder in development, Azure Cold blob storage when deployed. A bad setting
stops the boot rather than archive nothing.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import httpx
from app.logging import get_logger
from fastapi import FastAPI, Request
from thirdparty_client import (
    ArchiveHandle,
    EnvSecretReader,
    ThirdPartyExecutor,
    start_archive_from_env,
)

log = get_logger(__name__)


@dataclass
class ThirdPartyRuntime:
    executor: ThirdPartyExecutor
    archive: ArchiveHandle | None


async def start_thirdparty(
    app: FastAPI,
    env: Mapping[str, str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> ThirdPartyRuntime:
    """Start the archive named by the environment and build the executor on `app.state`.

    `client` is for tests (an HTTP client with a fake transport); the executor owns its own client
    otherwise and closes it in `stop_thirdparty`.
    """
    env = os.environ if env is None else env
    archive = await start_archive_from_env(env)
    executor = ThirdPartyExecutor(
        sink=archive.sink if archive is not None else None,
        secrets=EnvSecretReader(env),
        client=client,
    )
    app.state.thirdparty_executor = executor
    log.info("thirdparty_executor_started", archive=archive is not None)
    return ThirdPartyRuntime(executor=executor, archive=archive)


async def stop_thirdparty(runtime: ThirdPartyRuntime) -> None:
    """Close the HTTP client, then drain and close the archive (so the last records are written)."""
    await runtime.executor.aclose()
    if runtime.archive is not None:
        await runtime.archive.aclose()
    log.info("thirdparty_executor_stopped")


def get_thirdparty_executor(request: Request) -> ThirdPartyExecutor:
    """FastAPI dependency: the app's executor."""
    executor = getattr(request.app.state, "thirdparty_executor", None)
    if not isinstance(executor, ThirdPartyExecutor):
        raise RuntimeError("the third-party executor is not started (see app.thirdparty)")
    return executor
