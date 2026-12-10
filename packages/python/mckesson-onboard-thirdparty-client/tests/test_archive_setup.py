from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from thirdparty_client.archive_setup import start_archive_from_env
from thirdparty_client.errors import ArchiveConfigError
from thirdparty_client.sinks import LocalFileSink


def _env(**values: str) -> dict[str, str]:
    return {"ENVIRONMENT": "local", **values}


async def test_the_archive_is_off_by_default() -> None:
    assert await start_archive_from_env({}) is None
    assert await start_archive_from_env({"THIRDPARTY_ARCHIVE_BACKEND": "off"}) is None
    assert await start_archive_from_env({"THIRDPARTY_ARCHIVE_BACKEND": " "}) is None


async def test_local_returns_a_handle_with_a_file_sink(tmp_path: Path) -> None:
    handle = await start_archive_from_env(
        _env(THIRDPARTY_ARCHIVE_BACKEND="local", THIRDPARTY_ARCHIVE_LOCAL_DIR=str(tmp_path))
    )
    assert handle is not None
    assert isinstance(handle.sink, LocalFileSink)
    await handle.aclose()


async def test_local_defaults_to_a_logs_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    handle = await start_archive_from_env(_env(THIRDPARTY_ARCHIVE_BACKEND="local"))
    assert handle is not None
    handle.sink.submit(  # type: ignore[attr-defined]
        {"time": "2026-12-10T09:30:15.123+00:00", "response_id": "r", "third_party_service": "s"}
    )
    assert list((tmp_path / "logs" / "thirdparty-archive").rglob("*.json"))


@pytest.mark.parametrize("environment", [None, "", "prod", "production", "dev", "qa"])
async def test_local_is_refused_outside_local_development(environment: str | None) -> None:
    env: dict[str, str] = {"THIRDPARTY_ARCHIVE_BACKEND": "local"}
    if environment is not None:
        env["ENVIRONMENT"] = environment
    with pytest.raises(ArchiveConfigError, match="local"):
        await start_archive_from_env(env)


async def test_an_unknown_backend_is_refused() -> None:
    with pytest.raises(ArchiveConfigError, match="THIRDPARTY_ARCHIVE_BACKEND"):
        await start_archive_from_env(_env(THIRDPARTY_ARCHIVE_BACKEND="s3"))


@pytest.mark.parametrize(
    "env",
    [
        {},  # nothing
        {"THIRDPARTY_ARCHIVE_ACCOUNT_URL": "http://a.blob.core.windows.net", "X": "c"},  # not https
        {"THIRDPARTY_ARCHIVE_ACCOUNT_URL": "https://a.blob.core.windows.net"},  # no container
        {"THIRDPARTY_ARCHIVE_CONTAINER": "c"},  # no account
    ],
)
async def test_azure_needs_an_https_account_and_a_container(env: dict[str, Any]) -> None:
    with pytest.raises(ArchiveConfigError):
        await start_archive_from_env(_env(THIRDPARTY_ARCHIVE_BACKEND="azure", **env))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("THIRDPARTY_ARCHIVE_BLOB_TIER", "Archive"),
        ("THIRDPARTY_ARCHIVE_QUEUE_SIZE", "many"),
        ("THIRDPARTY_ARCHIVE_QUEUE_SIZE", "0"),
    ],
)
async def test_azure_refuses_a_bad_tier_or_queue_size(name: str, value: str) -> None:
    env = _env(
        THIRDPARTY_ARCHIVE_BACKEND="azure",
        THIRDPARTY_ARCHIVE_ACCOUNT_URL="https://a.blob.core.windows.net",
        THIRDPARTY_ARCHIVE_CONTAINER="c",
    )
    env[name] = value
    with pytest.raises(ArchiveConfigError, match=name):
        await start_archive_from_env(env)


async def test_azure_starts_and_closes_with_the_settings() -> None:
    pytest.importorskip("azure.storage.blob")
    handle = await start_archive_from_env(
        _env(
            THIRDPARTY_ARCHIVE_BACKEND="azure",
            THIRDPARTY_ARCHIVE_ACCOUNT_URL="https://a.blob.core.windows.net/",
            THIRDPARTY_ARCHIVE_CONTAINER="thirdparty",
        )
    )
    assert handle is not None
    await handle.aclose()  # nothing queued: closes without contacting Azure
