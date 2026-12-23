"""Start the real user-service and case-service for the integration tests.

Each runs as its own ``uvicorn`` process in its own virtualenv (the services are separate
deployables with separate dependencies), on a free port, against the throwaway database, with keys
generated for the run. Only the processes started here are stopped here.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

REPO = Path(__file__).resolve().parents[3]
LOGGING_SRC = REPO / "packages" / "python" / "mckesson-onboard-logging" / "src"
SHARED_API_SRC = REPO / "packages" / "python" / "mckesson-onboard-shared-api" / "src"
CALLER = "workflow-runner"
# The staff BFF's own key of case-service: the onboarding settings are saved through it (the itests
# save a setting the way the settings screen does).
STAFF_CALLER = "bff-internal"


@dataclass(frozen=True)
class ServiceUrls:
    case_url: str
    case_token: str
    case_staff_token: str
    user_url: str
    user_token: str


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _clean_env() -> dict[str, str]:
    """The environment without the runner's virtualenv: with it set, poetry would answer with the
    runner's own environment instead of the service's."""
    return {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONHOME")}


def _python_of(service_dir: Path) -> Path:
    """The interpreter of the service's own poetry virtualenv."""
    found = subprocess.run(
        ["poetry", "-C", str(service_dir), "env", "info", "-p"],
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
    ).stdout.strip()
    venv = Path(found)
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _start(
    name: str, service_dir: Path, port: int, env: dict[str, str], log: IO[bytes]
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            str(_python_of(service_dir)),
            "-m",
            "uvicorn",
            "--factory",
            "app.main:create_app",
            "--app-dir",
            "src",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        cwd=service_dir,
        env={
            **_clean_env(),
            "PYTHONPATH": os.pathsep.join([str(LOGGING_SRC), str(SHARED_API_SRC)]),
            "LOG_TO_FILE": "false",
            **env,
        },
        stdout=log,
        stderr=subprocess.STDOUT,
    )


def _wait_ready(url: str, proc: subprocess.Popen[bytes], log_path: Path, name: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{name} exited: {log_path.read_text()[-2000:]}")
        try:
            with urllib.request.urlopen(f"{url}/ready", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.3)
    raise RuntimeError(f"{name} was not ready in 60s: {log_path.read_text()[-2000:]}")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    """Stop the process this module started, and what it started: on Windows a virtualenv's
    ``python.exe`` is a launcher that runs the real interpreter as a child."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


@contextmanager
def running_services(database_url: str) -> Iterator[ServiceUrls]:
    """The two services, started and ready; stopped when the block ends."""
    plain_url = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    urls = ServiceUrls(
        case_url=f"http://127.0.0.1:{_free_port()}",
        case_token=secrets.token_urlsafe(32),
        case_staff_token=secrets.token_urlsafe(32),
        user_url=f"http://127.0.0.1:{_free_port()}",
        user_token=secrets.token_urlsafe(32),
    )
    services_dir = REPO / "services"
    procs: list[subprocess.Popen[bytes]] = []
    logs: list[IO[bytes]] = []
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for name, directory, url, token_var, token in (
                (
                    "user-service",
                    "mckesson-onboard-user-service",
                    urls.user_url,
                    "USER_SERVICE_TOKENS",
                    urls.user_token,
                ),
                (
                    "case-service",
                    "mckesson-onboard-case-service",
                    urls.case_url,
                    "CASE_SERVICE_TOKENS",
                    urls.case_token,
                ),
            ):
                log_path = Path(tmp) / f"{name}.log"
                log = log_path.open("wb")
                logs.append(log)
                proc = _start(
                    name,
                    services_dir / directory,
                    int(url.rsplit(":", 1)[1]),
                    {
                        "DATABASE_URL": plain_url,
                        token_var: json.dumps(
                            {CALLER: token}
                            if name == "user-service"
                            else {CALLER: token, STAFF_CALLER: urls.case_staff_token}
                        ),
                        "ENVIRONMENT": "local",
                        "DB_POOL_SIZE": "3",
                    },
                    log,
                )
                procs.append(proc)
            for (name, url), proc in zip(
                (("user-service", urls.user_url), ("case-service", urls.case_url)),
                procs,
                strict=True,
            ):
                _wait_ready(url, proc, Path(tmp) / f"{name}.log", name)
            yield urls
        finally:
            for proc in procs:
                _stop(proc)
            for log in logs:
                log.close()
