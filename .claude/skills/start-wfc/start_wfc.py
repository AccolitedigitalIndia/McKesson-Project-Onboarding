"""Start everything the Workflow Test Console (WFC) needs on this machine, or stop what this script started.

Run from anywhere: `python .claude/skills/start-wfc/start_wfc.py [--profile local|local_mock] [--stop]`.

Profiles (what the staff API runs with; both keep ENVIRONMENT=local for the developer-only switches):
  local       (default) the same as dev and QA: email + password sign-in (/login/ba), sessions and cases in the
              database (SESSION_BACKEND=db, CASE_SOURCE=db). Needs reset-local-db first (it creates the users).
              Both profiles refuse a database host that is not this machine, and local_mock needs reset-local-db too
              (the portal.admin role and the McKesson tenant): it is checked before anything starts.
  local_mock  no real sign-in and no database cases: the mock staff sign-in (SIGNIN_GATEWAY=mock, in-memory
              sessions) and the mock cases. The mock administrator gets a database row so the console works.

Starts, in this order, each only if its port is free (a port already in use is reported, never killed):
Temporal dev server 7233, user-service 8003, case-service 8006, configurator-service 8010, workflow runner 8004 (scripts/dev-start.ps1),
bff-internal 8001 (email + password sign-in), web-internal 5174. Logs go to <repo>/logs/wfc-<name>.log (git-ignored);
the process ids this script started go to logs/wfc-pids.json, and --stop ends only those.

The database URL comes from DATABASE_URL, else from apps/mckesson-onboard-bff-internal/.env, and is handed to the
children through their environment only: it is never printed or written. The service keys below are local development
keys, not secrets.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reset-local-db"))
from reset_local_db import assert_local_database  # noqa: E402

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pnpm-workspace.yaml").exists())
LOGS = REPO / "logs"
PIDS = LOGS / "wfc-pids.json"
STARTS = LOGS / "wfc-pid-starts.json"  # name -> epoch seconds when the script launched it
ENV_FILE = REPO / "apps" / "mckesson-onboard-bff-internal" / ".env"
RUNNER = REPO / "services" / "mckesson-onboard-workflow-runner"

# Local development keys. Each caller has its own (a service refuses a list with a repeated key).
# Port each started process must still listen on before --stop ends it (the runner has its own stop script)
PORTS = {
    "temporal": 7233,
    "user-service": 8003,
    "configurator-service": 8010,
    "bff-internal": 8001,
    "web-internal": 5174,
}

K_RUNNER_USER = "dev-runner-user-service-0123456789"  # also dev-start.ps1's default
K_CONF_USER = "dev-configurator-user-service-0123456789"
K_BFF_USER = "dev-bff-internal-user-service-0123456789"
K_RUNNER_CASE = "dev-runner-case-service-0123456789"  # also dev-start.ps1's default
K_RUNNER_CONF = "dev-runner-configurator-0123456789"  # also dev-start.ps1's default
K_BFF_CONF = "dev-bff-internal-configurator-0123456789"
K_BFF_RUNNER = "dev-token-0123456789-abcdefgh"  # dev-start.ps1's default WORKFLOW_RUNNER_TOKEN


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip().strip("'\"")
    if not url:
        sys.exit(f"DATABASE_URL is not set and {ENV_FILE.name} has none.")
    return url


def listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def answers(port: int, path: str) -> bool:
    if not path:  # a gRPC port (Temporal): an open port is all there is to check
        return listening(port)
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3)
        return True
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except Exception:  # noqa: BLE001 - not up yet
        return False


def wait_for(name: str, port: int, path: str, seconds: int) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if answers(port, path):
            return True
        time.sleep(2)
    print(f"  {name}: no answer on {port} after {seconds}s, see logs/wfc-{name}.log")
    return False


def spawn(name: str, cmd: list[str], cwd: Path, env: dict[str, str]) -> int:
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f"wfc-{name}.log", "ab")  # noqa: SIM115 - the child keeps it
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        creationflags=flags,
    )
    return proc.pid


def temporal_exe() -> str | None:
    found = shutil.which("temporal")
    if found:
        return found
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for hit in base.glob("Temporal.TemporalCLI_*/temporal.exe"):
        return str(hit)
    return None


def image_of(pid: int) -> str | None:
    """The program name of a running pid (lower case), or None when no such process is running."""
    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True
    ).stdout
    for line in out.splitlines():
        cols = next(csv.reader([line]), [])
        if len(cols) > 1 and cols[1] == str(pid):
            return cols[0].lower()
    return None


def created_at(pid: int) -> float | None:
    """When the process with this pid was created (epoch seconds), or None when it cannot be read."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"[DateTimeOffset]::new((Get-Process -Id {pid}).StartTime).ToUnixTimeSeconds()"],
        capture_output=True, text=True,
    ).stdout.strip()
    return float(out) if out.isdigit() else None


# What this script starts (the first process of each tree); anything else on a recorded pid is a reused pid.
OWN_IMAGES = ("python", "node", "temporal", "poetry", "pnpm", "cmd", "powershell", "pwsh")


def own_image(image: str) -> bool:
    return image.removesuffix(".exe") in OWN_IMAGES


def pid_alive(pid: int) -> bool:
    return image_of(pid) is not None


def stop() -> None:
    started = json.loads(PIDS.read_text()) if PIDS.exists() else {}
    try:
        times = json.loads(STARTS.read_text()) if STARTS.exists() else {}
    except (OSError, ValueError):
        times = {}
    for name, pid in started.items():
        if name == "runner":
            continue
        # A recorded pid can be dead, or reused by an unrelated program after a reboot. Alive with a program
        # this script starts: end it, also while its port is not listening yet (a slow start or a hung one).
        image = image_of(pid)
        if image is None:
            print(f"{name} ({pid}): not running, entry dropped")
            continue
        # The pid is ours only if the process was created before the script launched it (a reused pid is newer).
        launched = times.get(name)  # None for an entry from before the start times were recorded: image check only
        made = created_at(pid)
        reused = launched is not None and made is not None and made > launched + 5
        if not own_image(image) or reused:
            print(f"{name} ({pid}): the pid now belongs to another program ({image}), left alone, entry dropped")
            continue
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        print(f"stopped {name} ({pid})")
    if "runner" in started:
        subprocess.run(
            ["powershell", "-NoProfile", "-File", str(RUNNER / "scripts" / "dev-stop.ps1")], cwd=RUNNER
        )
    PIDS.unlink(missing_ok=True)
    STARTS.unlink(missing_ok=True)
    print("done: only what this script started was stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true", help="stop what this script started")
    parser.add_argument(
        "--profile", choices=["local", "local_mock"], default="local", help="see the top of this file"
    )
    args = parser.parse_args()
    if args.stop:
        stop()
        return

    url = database_url()
    host = assert_local_database(url)  # before anything starts; only the host is printed
    print(f"database host: {host}")
    base = {**os.environ, "DATABASE_URL": url}
    poetry = shutil.which("poetry") or "poetry"
    pnpm = shutil.which("pnpm.cmd") or shutil.which("pnpm") or "pnpm"
    if args.profile == "local_mock":
        # first, so a database without the portal.admin role / McKesson tenant (not reset yet) fails before any start
        print("local_mock: seeding the mock administrator (needs reset-local-db to have run) ...")
        subprocess.run(
            [poetry, "run", "python", str(Path(__file__).with_name("seed_wfc_admin.py"))],
            check=True, env=base, cwd=RUNNER,
        )
    started: dict[str, int] = json.loads(PIDS.read_text()) if PIDS.exists() else {}
    report: list[tuple[str, int, str]] = []
    # what each service launched by this run needs to be started again (the settle check below)
    specs: dict[str, tuple[int, str, list[str], Path, dict[str, str], int]] = {}

    def record(name: str, cmd: list[str], cwd: Path, env: dict[str, str]) -> None:
        """Start the process; write its pid and launch time (--stop checks both)."""
        started[name] = spawn(name, cmd, cwd, env)
        PIDS.write_text(json.dumps(started))
        times = json.loads(STARTS.read_text()) if STARTS.exists() else {}
        times[name] = time.time()
        STARTS.write_text(json.dumps(times))

    def launch(name: str, port: int, path: str, cmd: list[str], cwd: Path, env: dict[str, str], wait: int = 90):
        if listening(port):
            report.append((name, port, "already running (left alone)"))
            return
        print(f"starting {name} on {port} ...")
        specs[name] = (port, path, cmd, cwd, env, wait)
        record(name, cmd, cwd, env)
        ok = wait_for(name, port, path, wait)
        report.append((name, port, "up" if ok else "NOT UP, see logs/wfc-" + name + ".log"))

    # 1. Temporal (workflows run on it)
    exe = temporal_exe()
    if exe:
        launch("temporal", 7233, "", [exe, "server", "start-dev", "--headless"], REPO, os.environ.copy(), 60)
    else:
        report.append(("temporal", 7233, "temporal CLI not found: winget install Temporal.TemporalCLI"))

    # 2. user-service
    user_tokens = {"workflow-runner": K_RUNNER_USER, "configurator-service": K_CONF_USER, "bff-internal": K_BFF_USER}
    launch(
        "user-service", 8003, "/ready",
        [poetry, "run", "uvicorn", "--factory", "app.main:create_app", "--app-dir", "src", "--port", "8003"],
        REPO / "services" / "mckesson-onboard-user-service",
        {**base, "ENVIRONMENT": "local", "USER_SERVICE_TOKENS": json.dumps(user_tokens)},
    )

    # 2b. case-service: the runner's start event is refused (503) without it
    launch(
        "case-service", 8006, "/ready",
        [poetry, "run", "uvicorn", "--factory", "app.main:create_app", "--app-dir", "src", "--port", "8006"],
        REPO / "services" / "mckesson-onboard-case-service",
        {
            **base,
            "ENVIRONMENT": "local",
            "CASE_SERVICE_TOKENS": json.dumps({"workflow-runner": K_RUNNER_CASE}),
            # mckesson_logging and shared_api are not installed packages of this service (see its pyproject.toml): put their source on the path
            "PYTHONPATH": os.pathsep.join(
                str(REPO / "packages" / "python" / pkg / "src")
                for pkg in ("mckesson-onboard-logging", "mckesson-onboard-shared-api")
            ),
        },
    )

    # 3. configurator-service
    launch(
        "configurator-service", 8010, "/ready",
        [poetry, "run", "uvicorn", "--factory", "app.main:create_app", "--app-dir", "src", "--port", "8010"],
        REPO / "services" / "mckesson-onboard-configurator-service",
        {
            **base,
            "ENVIRONMENT": "local",
            "CONFIGURATOR_ALLOW_DEV_ACTOR": "true",
            "CONFIGURATOR_SERVICE_TOKENS": json.dumps({"workflow-runner": K_RUNNER_CONF, "bff-internal": K_BFF_CONF}),
            "USER_SERVICE_URL": "http://localhost:8003",
            "USER_SERVICE_TOKEN": K_CONF_USER,
        },
    )

    # 4. workflow runner (its own script: console API on, Temporal engine, dev token, keys as above)
    if listening(8004):
        report.append(("runner", 8004, "already running (left alone)"))
    else:
        print("starting runner on 8004 ...")
        # Output to a file, not this script's pipe: the worker dev-start.ps1 leaves running would hold the pipe
        # open, and whoever reads this script's output would wait for it forever.
        LOGS.mkdir(exist_ok=True)
        with open(LOGS / "wfc-runner-start.log", "wb") as start_log:
            subprocess.run(
                ["powershell", "-NoProfile", "-File", str(RUNNER / "scripts" / "dev-start.ps1")],
                cwd=RUNNER, env=base, check=False, stdin=subprocess.DEVNULL,
                stdout=start_log, stderr=subprocess.STDOUT,
            )
        started["runner"] = 0
        PIDS.write_text(json.dumps(started))
        report.append(("runner", 8004, "up" if answers(8004, "/ready") else "NOT UP, see logs/worker-dev.log"))

    if args.profile == "local_mock":
        profile_env = {
            "SESSION_BACKEND": "memory",
            "SIGNIN_GATEWAY": "mock",
            "PASSWORD_LOGIN": "false",
            "CASE_SOURCE": "mock",
            "CASE_MOCK_PERSONAS": "true",
            "COOKIE_SECURE": "false",
        }
    else:
        profile_env = {
            "SESSION_BACKEND": "db",
            "SIGNIN_GATEWAY": "",  # a SIGNIN_GATEWAY=mock left in the .env must not win over the password sign-in
            "PASSWORD_LOGIN": "true",
            "CASE_SOURCE": "db",
            "CASE_MOCK_PERSONAS": "false",
            "COOKIE_SECURE": "false",
        }

    # 5. bff-internal: the process environment wins over its .env, so that file needs no edit
    launch(
        "bff-internal", 8001, "/auth/session",
        [poetry, "run", "uvicorn", "app.main:app", "--app-dir", "src", "--port", "8001", "--env-file", ".env"],
        REPO / "apps" / "mckesson-onboard-bff-internal",
        {
            **base,
            "ENVIRONMENT": "local",
            **profile_env,
            "WF_RUNNER_UI": "true",
            "WORKFLOW_RUNNER_URL": "http://localhost:8004",
            "WORKFLOW_RUNNER_TOKEN": K_BFF_RUNNER,
            "CONFIGURATOR_SERVICE_URL": "http://localhost:8010",
            "CONFIGURATOR_SERVICE_TOKEN": K_BFF_CONF,
            "USER_SERVICE_URL": "http://localhost:8003",
            "USER_SERVICE_TOKEN": K_BFF_USER,
        },
    )

    # 6. web-internal
    launch("web-internal", 5174, "/", [pnpm, "--filter", "@mckesson/web-internal", "dev"], REPO, os.environ.copy(), 90)

    # A service can answer once and still exit a moment later (a port held by an old process, a crash at the
    # first request). Wait, look again, and start once more what is gone, so "up" below means up now.
    if specs:
        print("checking that every service is still up ...")
        time.sleep(8)
        for i, (name, port, state) in enumerate(report):
            spec = specs.get(name)
            if spec is None or state != "up" or answers(spec[0], spec[1]):
                continue
            print(f"{name} stopped after it started: starting it again")
            # a new launch time too, or --stop would not end it
            record(name, spec[2], spec[3], spec[4])
            ok = wait_for(name, spec[0], spec[1], spec[5])
            report[i] = (name, port, "up (started again after it had stopped)" if ok else f"NOT UP, see logs/wfc-{name}.log")

    print()
    for name, port, state in report:
        print(f"{name:<22}{port:<7}{state}")
    if args.profile == "local_mock":
        print("\nSign in:  http://localhost:5174/auth/login?login_hint=admin@mckesson.example   (mock sign-in)")
    else:
        print("\nSign in:  http://localhost:5174/login/ba   (email + password, as in dev and QA)")
    print("Console:  http://localhost:5174/internal/admin/console")
    print("Stop:     python .claude/skills/start-wfc/start_wfc.py --stop")


if __name__ == "__main__":
    main()
