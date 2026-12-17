# ruff: noqa: E501
"""Migrations CCD_0003 and CCD_0004: the columns and the table the Command Center dashboard needs.

CCD_0003 adds ``case_number`` and ``priority_score`` (``runtime.onboarding_case``), ``due_at``
(``runtime.exception_instance``), ``read_at`` (``runtime.outbox_action``) and ``action_label``
(``config.notification_template``). CCD_0004 adds ``runtime.sync_run``. The behaviour tests run in a
transaction that is rolled back; the round-trip test downgrades and upgrades the shared test database
(and restores head), so it needs a throwaway database and a serial run.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import MODULE_ROOT, alembic, must_fail, new_tenant, revision_before, scalar

VERSIONS = Path(MODULE_ROOT) / "migrations" / "versions"

COLUMN = (
    "SELECT data_type || '/' || is_nullable || '/' || coalesce(column_default, '') FROM information_schema.columns "
    "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
)
HAS_COLUMN = (
    "SELECT count(*) FROM information_schema.columns "
    "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
)
HAS_TABLE = (
    "SELECT count(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = :t"
)

NEW_COLUMNS = [
    ("runtime", "onboarding_case", "case_number"),
    ("runtime", "onboarding_case", "priority_score"),
    ("runtime", "exception_instance", "due_at"),
    ("runtime", "outbox_action", "read_at"),
    ("config", "notification_template", "action_label"),
]


def _migration(name: str):  # type: ignore[no-untyped-def]
    """Load a revision file by name (the versions folder is not a package)."""
    spec = importlib.util.spec_from_file_location(name, next(VERSIONS.glob(f"{name}_*.py")))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _case(conn: AsyncConnection, tenant: str, opportunity: str) -> str:
    """A case with the parents it needs; returns its uid."""
    params = {"s": SYSTEM_USER_UID, "tenant": tenant, "owner": PROVIDER_SOLUTIONS_TENANT_UID}
    suffix = opportunity.replace("-", "_")
    ct = await scalar(
        conn,
        "INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name) "
        "VALUES (:s, :s, :k, 'CCD test') RETURNING uid",
        k=f"ccd_{suffix}",
        s=SYSTEM_USER_UID,
    )
    wf = await scalar(
        conn,
        "INSERT INTO config.workflow (created_by, updated_by, workflow_key, name, config_scope) "
        "VALUES (:s, :s, :k, 'CCD test', 'provider') RETURNING uid",
        k=f"ccd_{suffix}",
        s=SYSTEM_USER_UID,
    )
    version = await scalar(
        conn,
        "INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no) "
        "VALUES (:s, :s, :wf, 1) RETURNING uid",
        wf=wf,
        s=SYSTEM_USER_UID,
    )
    return str(
        await scalar(
            conn,
            "INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, owning_tenant_uid, "
            "opportunity_id, customer_type_uid, workflow_version_uid) "
            "VALUES (:s, :s, :tenant, :owner, :opp, :ct, :version) RETURNING uid",
            opp=opportunity,
            ct=ct,
            version=version,
            **params,
        )
    )


# --- CCD_0003: the columns ----------------------------------------------------------------------


async def test_the_new_columns_exist_with_the_proposed_types(conn: AsyncConnection) -> None:
    case_number = str(await scalar(conn, COLUMN, s="runtime", t="onboarding_case", c="case_number"))
    # Postgres stores the default as ('CASE-'::text || lpad(nextval(...)::text, 6, '0'::text)).
    assert case_number.startswith("text/NO/(") and "onboarding_case_number_seq" in case_number
    assert await scalar(conn, COLUMN, s="runtime", t="onboarding_case", c="priority_score") == (
        "integer/NO/0"
    )
    for schema, table, name, kind in [
        ("runtime", "exception_instance", "due_at", "timestamp with time zone/YES/"),
        ("runtime", "outbox_action", "read_at", "timestamp with time zone/YES/"),
        ("config", "notification_template", "action_label", "text/YES/"),
    ]:
        assert await scalar(conn, COLUMN, s=schema, t=table, c=name) == kind


async def test_every_case_gets_its_own_readable_number(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn, "CCD1")
    first = await _case(conn, tenant, "ccd-0003-a")
    second = await _case(conn, tenant, "ccd-0003-b")
    numbers = [
        await scalar(conn, "SELECT case_number FROM runtime.onboarding_case WHERE uid = :u", u=u)
        for u in (first, second)
    ]
    assert all(re.fullmatch(r"CASE-\d{6,}", str(n)) for n in numbers), numbers
    assert numbers[0] != numbers[1]


async def test_a_case_number_cannot_be_used_twice(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn, "CCD2")
    first = await _case(conn, tenant, "ccd-0003-c")
    second = await _case(conn, tenant, "ccd-0003-d")
    await must_fail(
        conn,
        "UPDATE runtime.onboarding_case SET case_number = (SELECT case_number FROM runtime.onboarding_case WHERE uid = :a) "
        "WHERE uid = :b",
        "onboarding_case_case_number_uk",
        a=first,
        b=second,
    )


async def test_the_priority_score_starts_at_zero_and_is_never_negative(
    conn: AsyncConnection,
) -> None:
    tenant = await new_tenant(conn, "CCD3")
    case = await _case(conn, tenant, "ccd-0003-e")
    assert (
        await scalar(
            conn, "SELECT priority_score FROM runtime.onboarding_case WHERE uid = :u", u=case
        )
        == 0
    )
    await conn.execute(
        text("UPDATE runtime.onboarding_case SET priority_score = 80 WHERE uid = :u"), {"u": case}
    )
    await must_fail(
        conn,
        "UPDATE runtime.onboarding_case SET priority_score = -1 WHERE uid = :u",
        "onboarding_case_priority_score_ck",
        u=case,
    )


# --- CCD_0004: the sync-run table --------------------------------------------------------------


async def _run(conn: AsyncConnection, status: str, finished: str, error: str | None = None) -> None:
    await conn.execute(
        text(
            "INSERT INTO runtime.sync_run (created_by, updated_by, source, status, finished_at, error) "
            f"VALUES (:s, :s, 'salesforce', :status, {finished}, :error)"
        ),
        {"s": SYSTEM_USER_UID, "status": status, "error": error},
    )


async def test_a_run_is_running_until_it_has_an_end_time(conn: AsyncConnection) -> None:
    await _run(conn, "running", "NULL")
    await _run(conn, "succeeded", "now()")
    await _run(conn, "failed", "now()", error="timeout")
    await must_fail(
        conn,
        "INSERT INTO runtime.sync_run (created_by, updated_by, source, status) "
        "VALUES (:s, :s, 'salesforce', 'succeeded')",
        "sync_run_finished_ck",
        s=SYSTEM_USER_UID,
    )
    await must_fail(
        conn,
        "INSERT INTO runtime.sync_run (created_by, updated_by, source, status, finished_at) "
        "VALUES (:s, :s, 'salesforce', 'running', now())",
        "sync_run_finished_ck",
        s=SYSTEM_USER_UID,
    )


async def test_only_a_failed_run_has_an_error_and_the_status_is_one_of_three(
    conn: AsyncConnection,
) -> None:
    await must_fail(
        conn,
        "INSERT INTO runtime.sync_run (created_by, updated_by, source, status, finished_at, error) "
        "VALUES (:s, :s, 'salesforce', 'succeeded', now(), 'boom')",
        "sync_run_error_ck",
        s=SYSTEM_USER_UID,
    )
    await must_fail(
        conn,
        "INSERT INTO runtime.sync_run (created_by, updated_by, source, status, finished_at) "
        "VALUES (:s, :s, 'salesforce', 'paused', now())",
        "sync_run_status_ck",
        s=SYSTEM_USER_UID,
    )
    await must_fail(
        conn,
        "INSERT INTO runtime.sync_run (created_by, updated_by, source) VALUES (:s, :s, '  ')",
        "sync_run_source_ck",
        s=SYSTEM_USER_UID,
    )


async def test_the_last_successful_sync_is_found_through_its_index(conn: AsyncConnection) -> None:
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM pg_indexes WHERE schemaname = 'runtime' AND indexname = 'sync_run_last_success'",
        )
        == 1
    )
    await _run(conn, "failed", "now()", error="timeout")
    await _run(conn, "succeeded", "now() - interval '3 hours'")
    await _run(conn, "succeeded", "now() - interval '1 hour'")
    last = await scalar(
        conn,
        "SELECT max(finished_at) = now() - interval '1 hour' FROM runtime.sync_run "
        "WHERE source = 'salesforce' AND status = 'succeeded'",
    )
    assert last is True


async def test_updated_at_moves_when_a_run_is_ended(conn: AsyncConnection) -> None:
    await _run(conn, "running", "NULL")
    await conn.execute(text("UPDATE runtime.sync_run SET updated_at = '2000-01-01'"))
    assert await scalar(conn, "SELECT min(updated_at) > '2020-01-01' FROM runtime.sync_run") is True


# --- both: safe to repeat, and they go back and forth --------------------------------------------


@pytest.mark.parametrize("name", ["CCD_0003", "CCD_0004"])
async def test_running_a_revision_again_changes_nothing(conn: AsyncConnection, name: str) -> None:
    """The release retry Job runs a revision a second time on a database that already has it."""
    for statement in _migration(name)._UPGRADE:
        await conn.exec_driver_sql(statement)
    for schema, table, column in NEW_COLUMNS:
        assert await scalar(conn, HAS_COLUMN, s=schema, t=table, c=column) == 1
    assert await scalar(conn, HAS_TABLE, s="runtime", t="sync_run") == 1


async def test_the_downgrade_takes_the_columns_and_the_table_away_and_upgrade_brings_them_back(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", revision_before("CCD_0003"))
        async with engine.connect() as c:
            assert await scalar(c, HAS_TABLE, s="runtime", t="sync_run") == 0
            for schema, table, column in NEW_COLUMNS:
                assert await scalar(c, HAS_COLUMN, s=schema, t=table, c=column) == 0
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM pg_class WHERE relname = 'onboarding_case_number_seq'",
                )
                == 0
            )
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, HAS_TABLE, s="runtime", t="sync_run") == 1
        for schema, table, column in NEW_COLUMNS:
            assert await scalar(c, HAS_COLUMN, s=schema, t=table, c=column) == 1
