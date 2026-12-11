"""Dev only: load or reset the workflow data of a LOCAL development database.

    poetry run python scripts/dev_db.py check        # does DATABASE_URL connect, and what is in it
    poetry run python scripts/dev_db.py seed         # load and publish the workflow (empty DB)
    poetry run python scripts/dev_db.py reset --yes  # wipe the workflow data, then seed it again

``DATABASE_URL`` (environment) says which database: it holds a password, so it is never kept in a
file. Run it from ``services/workflow-worker`` with ``poetry run``.

``seed`` applies the scripts in ``int-test/db`` and publishes version 1, then loads and publishes
workflow v2 (``int-test/db/v2``, customer type ``wf_v2``). A published version cannot
be changed, so seeding a database that is already seeded is refused: use ``reset``.

``reset`` drops migration WFE_0001 (the workflow schema, so every onboarding, task, inbox and
outbox row goes), removes the customers the worker made (``OPP_`` tenants and their pending users),
applies the migrations again and seeds. It changes nothing else of the database. It refuses a
database that is not on this machine unless ``--allow-remote`` is given, and it needs ``--yes``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]  # services/workflow-worker
MIGRATIONS = ROOT.parents[1] / "packages" / "python" / "db-migrations"
sys.path.insert(0, str(ROOT))  # the helper that reads the seed scripts lives in tests/


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        sys.exit(
            "DATABASE_URL is not set. Example: postgresql://user:password@localhost:5432/mckesson_dev"
        )
    return url


def describe(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.hostname or '?'}:{parts.port or 5432}/{parts.path.lstrip('/')}"


def alembic(url: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), *args],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url},
    )


async def seed(url: str) -> None:
    from mckesson_db import normalize_url
    from sqlalchemy.ext.asyncio import create_async_engine

    from tests.sql_files import SCRIPTS_DIR, scripts, statements

    engine = create_async_engine(normalize_url(url))
    try:
        async with engine.connect() as conn:
            published = (
                await conn.exec_driver_sql(
                    "SELECT count(*) FROM config.workflow_version WHERE status = 'published'"
                )
            ).scalar_one()
        if published:
            sys.exit("The workflow is already seeded and published. Use: dev_db.py reset --yes")
        async with engine.begin() as conn:
            # the 21-step workflow, then workflow v2 (customer type wf_v2), each published
            v2 = sorted((SCRIPTS_DIR / "v2").glob("*.sql"))
            for path in [*scripts(), SCRIPTS_DIR / "publish" / "090_publish.sql", *v2]:
                for statement in statements(path.read_text(encoding="utf-8")):
                    await conn.exec_driver_sql(statement)
    finally:
        await engine.dispose()
    print("seeded and published")


async def wipe_customers(url: str) -> None:
    """The customers the worker made, which nothing references once the workflow schema is gone."""
    import asyncpg
    from mckesson_db import normalize_url

    plain = normalize_url(url).replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(plain)
    try:
        async with conn.transaction():
            tenants = [
                r["uid"]
                for r in await conn.fetch(
                    "SELECT uid FROM onboard.tenant "
                    "WHERE tenant_type = 'external' AND tenant_code LIKE 'OPP\\_%'"
                )
            ]
            users = [
                r["user_uid"]
                for r in await conn.fetch(
                    "SELECT DISTINCT ut.user_uid FROM onboard.user_tenant ut "
                    'JOIN onboard."user" u ON u.uid = ut.user_uid '
                    "WHERE ut.tenant_uid = ANY($1) AND u.user_type = 'external' "
                    "AND u.status = 'pending_approval'",
                    tenants,
                )
            ]
            await conn.execute(
                "DELETE FROM onboard.user_tenant WHERE tenant_uid = ANY($1)", tenants
            )
            left = await conn.fetchval(
                "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = ANY($1)", users
            )
            if left:
                sys.exit("A user of these tenants belongs to another tenant: not removing them.")
            await conn.execute('DELETE FROM onboard."user" WHERE uid = ANY($1)', users)
            await conn.execute("DELETE FROM onboard.tenant WHERE uid = ANY($1)", tenants)
        print(f"removed tenants: {len(tenants)} | users: {len(users)}")
    finally:
        await conn.close()


async def check(url: str) -> None:
    """Connects, and says which PostgreSQL it is and whether the workflow is there."""
    import asyncpg
    from mckesson_db import normalize_url

    plain = normalize_url(url).replace("postgresql+asyncpg://", "postgresql://", 1)
    try:
        conn = await asyncpg.connect(plain)
    except Exception as exc:  # noqa: BLE001 - say what failed, never the URL
        sys.exit(f"cannot connect to {describe(url)}: {type(exc).__name__}")
    try:
        print(f"connected to {describe(url)}")
        print(await conn.fetchval("SELECT split_part(version(), ' on ', 1)"))
        version = await conn.fetchval("SELECT to_regclass('alembic_version') IS NOT NULL")
        if not version:
            print("no migrations applied yet: run alembic upgrade head")
            return
        has = await conn.fetchval("SELECT to_regclass('config.workflow_version') IS NOT NULL")
        if not has:
            print("the workflow schema is not there: run alembic upgrade head")
            return
        published = await conn.fetchval(
            "SELECT count(*) FROM config.workflow_version WHERE status = 'published'"
        )
        cases = await conn.fetchval("SELECT count(*) FROM runtime.onboarding_case")
        state = "yes" if published else "no (run: dev_db.py seed)"
        print(f"workflow published: {state}; onboardings: {cases}")
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", choices=["check", "seed", "reset"])
    parser.add_argument("--yes", action="store_true", help="reset: yes, wipe the workflow data")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="reset: allow a database that is not on this machine",
    )
    args = parser.parse_args()
    url = database_url()
    target = describe(url)
    if args.command == "check":
        asyncio.run(check(url))
        return
    if args.command == "seed":
        print(f"seeding {target}")
        asyncio.run(seed(url))
        return
    host = urlsplit(url).hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1") and not args.allow_remote:
        sys.exit(f"{target} is not on this machine. Add --allow-remote only if you are sure.")
    if not args.yes:
        sys.exit(f"reset would wipe every onboarding in {target}. Run again with --yes.")
    print(f"resetting {target}")
    alembic(url, "downgrade", "WFE_0001-1")  # the revision before WFE_0001: only the workflow goes
    asyncio.run(wipe_customers(url))
    alembic(url, "upgrade", "head")
    asyncio.run(seed(url))


if __name__ == "__main__":
    main()
