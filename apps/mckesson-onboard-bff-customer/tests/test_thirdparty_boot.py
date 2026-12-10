"""Booting with the third-party executor: the package is found without pytest's path config, and a
failing shutdown step does not stop the Okta archive from being closed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from app import main as main_module
from fastapi import FastAPI

SRC = Path(main_module.__file__).resolve().parents[1]


def test_the_package_is_found_the_way_uvicorn_finds_it() -> None:
    """`pnpm dev` has no pytest `pythonpath`: `app/__init__.py` must put the package on sys.path."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(SRC)  # only the app itself, as `uvicorn --app-dir src` has it
    done = subprocess.run(  # noqa: S603 - fixed arguments, our own interpreter
        [sys.executable, "-c", "import app, thirdparty_client; print('ok')"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-400:]
    assert "ok" in done.stdout


class _FakeArchive:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


async def test_a_failing_thirdparty_shutdown_still_closes_the_okta_archive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    okta_archive = _FakeArchive()

    async def noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def start(_app: FastAPI) -> object:
        return object()

    async def stop(_runtime: object) -> None:
        raise RuntimeError("closing the third-party archive failed")

    monkeypatch.setattr(main_module, "init_session_login", noop)
    monkeypatch.setattr(main_module, "start_exchange_archive_from_env", lambda: okta_archive)
    monkeypatch.setattr(main_module, "start_thirdparty", start)
    monkeypatch.setattr(main_module, "stop_thirdparty", stop)
    monkeypatch.setattr(main_module, "dispose_engine", noop)

    with pytest.raises(RuntimeError, match="third-party archive failed"):
        async with main_module.lifespan(FastAPI()):
            pass

    assert okta_archive.closed
