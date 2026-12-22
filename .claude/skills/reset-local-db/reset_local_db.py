"""Drop and recreate the LOCAL development database, migrate it to head, seed the workflow.

Run from services/mckesson-onboard-workflow-runner:
`poetry run python ../../.claude/skills/reset-local-db/reset_local_db.py --yes`.

The URL comes from DATABASE_URL (environment), else from the DATABASE_URL line of
apps/mckesson-onboard-bff-internal/.env. It is read inside this process only: it is never
printed, written or passed anywhere but to the database driver and the two child processes
below. Only the host, port and database name are printed.

Refuses: a host that is not this machine, a database name other than exactly `mckasson_dev` (unless
`--confirm-name <name>` repeats the name: a port-forward to the shared dev database also lands on localhost),
and a run without --yes.
Steps: terminate every connection, DROP DATABASE, CREATE DATABASE, `alembic upgrade head`,
`scripts/dev_db.py seed`, then the proposed permission matrix for the roles that hold nothing.
`--matrix-only` runs only the last step on the existing database.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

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


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def assert_local_database(url: str) -> str:
    """Exit unless the database host is this machine. Returns the host; the URL is never printed."""
    parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    host = parts.hostname or ""
    # ?host= / ?hostaddr= make the driver connect elsewhere than the URL host says
    if {"host", "hostaddr"} & set(parse_qs(parts.query)):
        sys.exit("the database URL carries a host/hostaddr query parameter: refusing.")
    if host not in LOCAL_HOSTS:
        sys.exit(f"database host '{host}' is not this machine: refusing.")
    return host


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


async def apply_visibility(conn, roles) -> None:  # type: ignore[no-untyped-def]
    """Give the visibility codes (migration VIS_0001) to the roles that now hold a permission.

    The migration ran before `apply_matrix` gave the team lead its permissions, so it found a role
    that held nothing and mapped nothing: map the code here, the same way (only to a role that
    holds something, so no role gains a sign-in it did not have)."""
    for role, codes in roles.items():
        for code in sorted(codes):
            await conn.execute(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = $1 AND p.code = $2 "
                "AND EXISTS (SELECT 1 FROM onboard.auth_group_permission h "
                "WHERE h.group_uid = g.uid) "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING",
                role,
                code,
            )
            print(f"  {role}: {code} (view of every case in its tenants)")


async def apply_matrix(url: str) -> None:
    """Give each role that holds no permission the PROPOSED matrix's permissions.

    The matrix is mckesson_db.permission_matrix. A role that holds nothing gets no session, so
    without this the onboarding team lead and specialist see "Your role is being set up". Local
    only; roles that already hold a mapping are left exactly as they are.
    """
    import asyncpg
    from mckesson_db.permission_matrix import ROLES, VISIBILITY_ROLES

    conn = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        async with conn.transaction():
            for role, codes in ROLES.items():
                group = await conn.fetchval(
                    "SELECT uid FROM onboard.auth_group WHERE group_name = $1", role
                )
                held = await conn.fetchval(
                    "SELECT count(*) FROM onboard.auth_group_permission WHERE group_uid = $1", group
                )
                if group is None or held:
                    continue
                for code in sorted(codes):
                    await conn.execute(
                        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                        "SELECT $1, uid FROM onboard.auth_permission WHERE code = $2 "
                        "ON CONFLICT (group_uid, permission_uid) DO NOTHING",
                        group,
                        code,
                    )
                print(f"  {role}: {len(codes)} permissions from the proposed matrix")
            await apply_visibility(conn, VISIBILITY_ROLES)
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="yes, drop the database")
    parser.add_argument(
        "--matrix-only", action="store_true", help="only apply the proposed permission matrix"
    )
    parser.add_argument(
        "--confirm-name",
        default="",
        help="allow a database name other than mckasson_dev: repeat the exact name",
    )
    args = parser.parse_args()
    url = database_url()
    parts = urlsplit(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    host, port, name = parts.hostname or "", parts.port or 5432, parts.path.lstrip("/")
    target = f"{host}:{port}/{name}"
    assert_local_database(url)
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        sys.exit(f"database '{name}' is not a plain name: refusing.")
    if name != "mckasson_dev" and args.confirm_name != name:
        sys.exit(
            f"database '{name}' is not mckasson_dev: refusing. A port-forward to a shared database also "
            f"appears as localhost; if '{name}' really is yours, repeat --confirm-name {name}."
        )
    if args.matrix_only:
        print(f"applying the proposed permission matrix to {target}")
        asyncio.run(apply_matrix(url))
        return
    if not args.yes:
        sys.exit(f"this drops {target} and everything in it. Run again with --yes.")
    print(f"dropping and recreating {target}")
    asyncio.run(recreate(url, name))
    # ENVIRONMENT=local runs the migrations meant for developer, dev and QA databases: the password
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
    print("applying the proposed permission matrix to the roles that hold nothing")
    asyncio.run(apply_matrix(url))
    print(f"done: {target} is at head with the workflow seeded and published")


if __name__ == "__main__":
    main()
