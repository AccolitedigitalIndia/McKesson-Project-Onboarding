"""The third-party executor in the BFF: built once at start-up, kept on `app.state`, read through a
dependency. No route uses it yet (the caller is a workflow action), so nothing here is public."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from app.thirdparty import get_thirdparty_executor, start_thirdparty, stop_thirdparty
from fastapi import FastAPI
from starlette.requests import Request
from thirdparty_client import ArchiveConfigError, LocalFileSink, ThirdPartyService

BODY = b'{"result_count": 1, "results": [{"number": "1467949560"}]}'


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=BODY))
    )


def _request(app: FastAPI) -> Request:
    return Request({"type": "http", "app": app, "headers": []})


async def test_start_puts_an_executor_on_the_app_and_stop_closes_it() -> None:
    app = FastAPI()

    runtime = await start_thirdparty(app, env={})

    assert app.state.thirdparty_executor is runtime.executor
    assert runtime.archive is None  # the archive is off unless configured
    await stop_thirdparty(runtime)


async def test_the_dependency_returns_the_executor_of_the_app() -> None:
    app = FastAPI()
    runtime = await start_thirdparty(app, env={})
    try:
        assert get_thirdparty_executor(_request(app)) is runtime.executor
    finally:
        await stop_thirdparty(runtime)


def test_the_dependency_refuses_when_nothing_was_started() -> None:
    with pytest.raises(RuntimeError, match="not started"):
        get_thirdparty_executor(_request(FastAPI()))


async def test_a_call_through_the_runtime_is_archived_to_the_local_folder(tmp_path: Path) -> None:
    app = FastAPI()
    env = {
        "ENVIRONMENT": "local",
        "THIRDPARTY_ARCHIVE_BACKEND": "local",
        "THIRDPARTY_ARCHIVE_LOCAL_DIR": str(tmp_path),
    }
    runtime = await start_thirdparty(app, env=env, client=_client())
    try:
        assert isinstance(runtime.archive.sink, LocalFileSink)  # type: ignore[union-attr]
        result = await runtime.executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"})
    finally:
        await stop_thirdparty(runtime)

    [stored] = list(tmp_path.rglob(f"*-{result.response_id}.json"))
    record = json.loads(stored.read_text(encoding="utf-8"))
    assert record["response"]["body"]["result_count"] == 1
    assert record["third_party_service"] == "npi_lookup"


async def test_a_bad_archive_setting_stops_the_start() -> None:
    with pytest.raises(ArchiveConfigError):
        await start_thirdparty(FastAPI(), env={"THIRDPARTY_ARCHIVE_BACKEND": "s3"})


async def test_local_is_refused_outside_local_development(tmp_path: Path) -> None:
    env = {"ENVIRONMENT": "production", "THIRDPARTY_ARCHIVE_BACKEND": "local"}
    with pytest.raises(ArchiveConfigError):
        await start_thirdparty(FastAPI(), env=env)


def test_the_real_app_starts_the_executor_in_its_lifespan(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    monkeypatch.delenv("THIRDPARTY_ARCHIVE_BACKEND", raising=False)
    app = create_app()
    with TestClient(app):
        assert app.state.thirdparty_executor is not None
    # the executor's HTTP client is closed at shutdown
    assert app.state.thirdparty_executor._client.is_closed  # noqa: SLF001


def test_the_real_app_refuses_to_boot_with_a_bad_archive_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    monkeypatch.setenv("THIRDPARTY_ARCHIVE_BACKEND", "s3")
    with pytest.raises(ArchiveConfigError), TestClient(create_app()):
        pass
