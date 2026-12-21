"""Drop and recreate the LOCAL development database, migrate it to head, seed the workflow.

Run from services/mckesson-onboard-workflow-runner:
`poetry run python ../../.claude/skills/reset-local-db/reset_local_db.py --yes`.

The URL comes from DATABASE_URL (environment), else from the DATABASE_URL line of
apps/mckesson-onboard-bff-internal/.env. It is read inside this process only: it is never
printed, written or passed anywhere but to the database driver and the two child processes
below. Only the host, port and database name are printed.

Refuses: a host that is not this machine, a database name without "dev" or "local" in it,
and a run without --yes.
Steps: terminate every connection, DROP DATABASE, CREATE DATABASE, `alembic upgrade head`,
`scripts/dev_db.py seed`.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pnpm-workspace.yaml").exists())
RUNNER = REPO / "services" / "mckesson-onboard-workflow-runner"
MIGRATIONS = REPO / "packages" / "python" / "mckesson-onboard-db"
ENV_FILE = REPO / "apps" / "mckesson-onboard-bff-internal" / ".env"


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip().strip("'\"")
    if not url:
        sys.exit(f"DATABASE_URL is not set and {ENV_FILE.name} has none.")
    return url


async def recreate(url: str, name: str) -> None:
    import asyncpg

    parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    admin = urlunsplit(parts._replace(path="/postgres"))
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            name,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="yes, drop the database")
    args = parser.parse_args()
    url = database_url()
    parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    host, port, name = parts.hostname or "", parts.port or 5432, parts.path.lstrip("/")
    target = f"{host}:{port}/{name}"
    if host not in ("localhost", "127.0.0.1", "::1"):
        sys.exit(f"{target} is not on this machine: refusing.")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name) or not re.search(r"dev|local", name):
        sys.exit(f"database '{name}' needs dev or local in its name: refusing.")
    if not args.yes:
        sys.exit(f"this drops {target} and everything in it. Run again with --yes.")
    print(f"dropping and recreating {target}")
    asyncio.run(recreate(url, name))
    # ENVIRONMENT=local runs the migrations that are for developer, dev and QA databases only: the password
    # sign-in tables, its test users (PWLOGIN_*) and the console role (WFRUNNER_0001).
    env = {**os.environ, "DATABASE_URL": url, "ENVIRONMENT": "local"}
    print("alembic upgrade head")
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), "upgrade", "head"],
        check=True,
        cwd=MIGRATIONS,
        env=env,
    )
    print("seeding and publishing the workflow")
    subprocess.run(
        [sys.executable, str(RUNNER / "scripts" / "dev_db.py"), "seed"],
        check=True,
        cwd=RUNNER,
        env=env,
    )
    print(f"done: {target} is at head with the workflow seeded and published")


if __name__ == "__main__":
    main()
