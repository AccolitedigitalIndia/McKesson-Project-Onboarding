"""Shared constants and helpers for the migration tests."""

from __future__ import annotations

import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from mckesson_db.constants import INTERNAL_TENANT_UID, SYSTEM_USER_UID
from mckesson_db.permission_matrix import ACTIONS, ROLE_DESCRIPTIONS, ROLES, role_type_of
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

MODULE_ROOT = Path(__file__).resolve().parents[1]  # packages/python/mckesson-onboard-db


def _current_head() -> str:
    """The one head revision of the migration scripts (the tests never name it, so a new
    migration, or a merge of branches, does not touch them)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head() or ""


HEAD = _current_head()


def script_head() -> str:
    """The newest migration, read from the migration files (adding one edits no test)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head() or ""


def revision_before(revision: str) -> str:
    """The revision a migration is based on (its `down_revision`).

    A test that steps back over one migration uses this, so it never names the one before it, and
    re-pointing a migration does not touch the tests."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    down = ScriptDirectory.from_config(config).get_revision(revision).down_revision
    assert isinstance(down, str), f"{revision} must have exactly one parent"
    return down


# The reserved internal tenant (McKesson), seeded by migration 0003.
INTERNAL_TENANT = str(INTERNAL_TENANT_UID)
ROOT_TENANT = INTERNAL_TENANT  # McKesson, the super tenant (uid ...010000 since MTIS_0001)
OLD_ROOT_TENANT = "00000000-0000-0000-0000-000000000001"  # its uid before MTIS_0001
UNASSIGNED_TENANT = "00000000-0000-0000-0000-000000000002"  # seeded by 0004
PS_TENANT = "00000000-0000-0000-0000-000000020000"  # Provider Solutions, seeded by MTIS_0001
SES_TENANT = "00000000-0000-0000-0000-000000030000"  # SES, seeded by MTIS_0001
# The system user, seeded by migration 0003. Tests that empty the user table leave it alone.
SYSTEM_USER = str(SYSTEM_USER_UID)
DELETE_OTHER_USERS = f"DELETE FROM onboard.\"user\" WHERE uid <> '{SYSTEM_USER}'"

# Every table in the onboard schema, in the order they are created.
TABLES = [
    "tenant",
    "user",
    "user_addon_info",
    "auth_group",
    "auth_permission",
    "auth_group_permission",
    "user_tenant",
    "user_group",
    "user_session",
    "user_okta_status_event",
    "user_credential",
    "job_run",
    "inactive_user_report_item",
]


def _base_url() -> str:
    return os.environ.get("MIGRATION_TEST_DATABASE_URL") or os.environ["TEST_DATABASE_URL"]


def sync_url() -> str:
    """The database these tests wipe: ``MIGRATION_TEST_DATABASE_URL`` (its own database, so a
    package that runs at the same time on ``TEST_DATABASE_URL`` is not wiped under), else
    ``TEST_DATABASE_URL``. Under pytest-xdist each worker gets a database of its own, the same name
    with the worker's id added (``..._gw0``): the tests wipe and rebuild the schemas, which two
    workers could not do in one database."""
    url = _base_url()
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker:
        return url
    parts = urlsplit(url)
    return parts._replace(path=f"{parts.path}_{worker}").geturl()


def admin_url() -> str:
    """The same server, the maintenance database (where CREATE DATABASE runs from)."""
    parts = urlsplit(sync_url())
    return (
        parts._replace(path="/postgres")
        .geturl()
        .replace("postgresql://", "postgresql+asyncpg://", 1)
    )


async def ensure_database() -> None:
    """Create the test database (the worker's, under xdist) if it does not exist yet."""
    assert_throwaway_database(sync_url())
    name = urlsplit(sync_url()).path.lstrip("/")
    admin = create_async_engine(admin_url(), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as c:
            found = (
                await c.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name})
            ).first()
            if found is None:
                await c.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        await admin.dispose()


def async_url() -> str:
    return sync_url().replace("postgresql://", "postgresql+asyncpg://", 1)


def alembic(*args: str, environment: str | None = "dev", seed: bool = False) -> str:
    """Run an Alembic command (``upgrade X``, ``downgrade X``) against the test database.

    ``environment`` is the ``ENVIRONMENT`` the migration runs with (default ``dev``): PWLOGIN_0001
    creates its table only in ``dev`` and ``qa``, and the model/database comparison needs it.
    ``None`` runs with ``ENVIRONMENT`` unset, as a production migration Job without it would.
    PWLOGIN_0002 (the dev/QA users) is skipped unless ``seed=True``: tests need empty tables.

    In this process, on a worker thread: ``migrations/env.py`` calls ``asyncio.run``, which cannot
    run inside the event loop of an async test, and a thread has none. Starting
    ``python -m alembic`` for each call cost seconds of imports every time; the tests that need a
    real second process (concurrent runs, a held lock) start their own with ``subprocess``.

    A failure is an ``AssertionError`` carrying the database's message, as the subprocess version
    gave (the tests that expect a refusal match on its text).
    """
    from concurrent.futures import ThreadPoolExecutor

    from alembic import command
    from alembic.config import Config

    out = io.StringIO()

    def run() -> None:
        config = Config(str(MODULE_ROOT / "alembic.ini"), stdout=out)
        config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
        verb, *rest = args
        getattr(command, verb)(config, *rest)

    # env.py reads DATABASE_URL when it runs: point it at the test database for this call only
    # (the wipe guard compares the two, so the real value is put back at once).
    previous = os.environ.get("DATABASE_URL")
    previous_environment = os.environ.get("ENVIRONMENT")
    previous_seed = os.environ.get("PWLOGIN_SEED")
    if seed:
        os.environ.pop("PWLOGIN_SEED", None)
    else:
        os.environ["PWLOGIN_SEED"] = "off"
    os.environ["DATABASE_URL"] = sync_url()
    if environment is None:
        os.environ.pop("ENVIRONMENT", None)
    else:
        os.environ["ENVIRONMENT"] = environment
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(run).result()
    except Exception as exc:
        raise AssertionError(f"alembic {' '.join(args)} failed: {exc}") from exc
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        if previous_environment is None:
            os.environ.pop("ENVIRONMENT", None)
        else:
            os.environ["ENVIRONMENT"] = previous_environment
        if previous_seed is None:
            os.environ.pop("PWLOGIN_SEED", None)
        else:
            os.environ["PWLOGIN_SEED"] = previous_seed
    return out.getvalue()


def assert_throwaway_database(url: str) -> None:
    """Refuse to wipe anything that is not clearly a throwaway database.

    The integration tests DROP the public, onboard, config and runtime schemas. The database name
    must say it is for testing, and it must not be the database DATABASE_URL points at (the one
    the app uses).
    """
    target = urlsplit(url)
    name = target.path.lstrip("/")
    if "test" not in name.lower():
        raise RuntimeError(
            "The test database URL (MIGRATION_TEST_DATABASE_URL or TEST_DATABASE_URL) points at "
            f"database '{name}'. These tests DROP its public and onboard schemas, so the name "
            "must contain 'test' (for example migrations_test)."
        )
    app = os.getenv("DATABASE_URL", "").strip()
    if app:
        other = urlsplit(app)
        if (other.hostname, other.port or 5432, other.path) == (
            target.hostname,
            target.port or 5432,
            target.path,
        ):
            raise RuntimeError(
                "the test database URL is the same database as DATABASE_URL; refusing to wipe it."
            )


# Held (on the maintenance database) while one worker drops its schemas.
WIPE_LOCK_KEY = 7_168_240_139_100_002


async def wipe_database() -> None:
    """Drop everything the migrations create, leaving an empty database.

    One worker at a time (pytest-xdist): ``DROP SCHEMA ... CASCADE`` over the whole schema takes
    thousands of locks in one transaction, and four of them at once exhaust the server's lock table
    (``max_locks_per_transaction``), failing with "out of shared memory"."""
    assert_throwaway_database(sync_url())
    gate = create_async_engine(admin_url(), isolation_level="AUTOCOMMIT")
    engine = create_async_engine(async_url())
    try:
        async with gate.connect() as lock:
            await lock.execute(text("SELECT pg_advisory_lock(:k)"), {"k": WIPE_LOCK_KEY})
            try:
                async with engine.begin() as c:
                    # the workflow engine schemas (migration WFE_0001) go first: they point at
                    # onboard.user
                    await c.execute(text("DROP SCHEMA IF EXISTS runtime CASCADE"))
                    await c.execute(text("DROP SCHEMA IF EXISTS audit CASCADE"))
                    await c.execute(text("DROP SCHEMA IF EXISTS config CASCADE"))
                    await c.execute(text("DROP SCHEMA IF EXISTS onboard CASCADE"))
                    await c.execute(text("DROP SCHEMA public CASCADE"))
                    await c.execute(text("CREATE SCHEMA public"))
            finally:
                await lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WIPE_LOCK_KEY})
    finally:
        await engine.dispose()
        await gate.dispose()


async def must_fail(conn: AsyncConnection, sql: str, reason: str, **params: object) -> None:
    """Run `sql` and require it to be rejected, with `reason` in the database's message."""
    savepoint = await conn.begin_nested()
    try:
        with pytest.raises(DBAPIError) as exc:
            await conn.execute(text(sql), params)
        assert reason in str(exc.value), f"rejected, but not by {reason}: {exc.value}"
    finally:
        await savepoint.rollback()


async def scalar(conn: AsyncConnection, sql: str, **params: object) -> object:
    return (await conn.execute(text(sql), params)).scalar_one()


async def column(conn: AsyncConnection, sql: str, **params: object) -> list[object]:
    return [r[0] for r in await conn.execute(text(sql), params)]


async def new_tenant(conn: AsyncConnection, code: str = "ACME") -> str:
    return str(
        await scalar(
            conn,
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
            "VALUES (:c, 'external', 'Customer') RETURNING uid",
            c=code,
        )
    )


async def new_user(
    conn: AsyncConnection,
    user_type: str,
    tenant_uid: str,
    email: str = "a@example.com",
    **extra: str,
) -> str:
    """A user, linked to `tenant_uid` through onboard.user_tenant."""
    cols = ["user_type", "email", "display_name", *extra]
    vals = [":user_type", ":email", "'Test'", *[f":{k}" for k in extra]]
    sql = f'INSERT INTO onboard."user" ({", ".join(cols)}) VALUES ({", ".join(vals)}) RETURNING uid'
    uid = str(await scalar(conn, sql, user_type=user_type, email=email, **extra))
    await link_tenant(conn, uid, tenant_uid)
    return uid


async def set_primary(
    conn: AsyncConnection, user_uid: str, primary: bool = True, login: str = "x@example.com"
) -> None:
    """Give an external user their `user_addon_info` row, with the `is_primary` flag (the contact
    who leads an onboarding). A user with no row counts as not primary and holds no permissions."""
    await conn.execute(
        text(
            "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
            "VALUES (:u, :l, :p)"
        ),
        {"u": user_uid, "l": login, "p": primary},
    )


async def link_tenant(conn: AsyncConnection, user_uid: str, tenant_uid: str) -> str:
    """Make the user a member of the tenant; returns the user_tenant uid."""
    return str(
        await scalar(
            conn,
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) RETURNING uid",
            u=user_uid,
            t=tenant_uid,
        )
    )


async def new_permission(conn: AsyncConnection, code: str = "case.view_all") -> str:
    return str(
        await scalar(
            conn, "INSERT INTO onboard.auth_permission (code) VALUES (:c) RETURNING uid", c=code
        )
    )


def regclass(table: str) -> str:
    """SQL expression for the regclass of a table in the onboard schema."""
    return f"('onboard.' || quote_ident('{table}'))::regclass"


async def grant_matrix(conn: AsyncConnection) -> None:
    """Give every role of the permission matrix the permissions it lists, inside the test's
    transaction (rolled back with it).

    Migration ROLE_0001 leaves every role with no permissions, so a test of what a role may do
    cannot read the migrated data: it states the matrix it wants, here.
    """
    for code, description in ACTIONS.items():
        await conn.execute(
            text(
                "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO UPDATE SET is_active = true"
            ),
            {"c": code, "d": description},
        )
    for role, codes in ROLES.items():
        await conn.execute(
            text(
                "INSERT INTO onboard.auth_group (group_name, description, role_type) "
                "VALUES (:n, :d, :t) ON CONFLICT (group_name) DO UPDATE SET is_active = true"
            ),
            {
                "n": role,
                "d": ROLE_DESCRIPTIONS.get(role),
                "t": role_type_of(role),
            },
        )
        for code in codes:
            await conn.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :n AND p.code = :c ON CONFLICT DO NOTHING"
                ),
                {"n": role, "c": code},
            )
