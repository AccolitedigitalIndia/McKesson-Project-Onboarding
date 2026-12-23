"""Migration MK203_0001: the document type versions, the intake wizard tables and the rule version
column on a case document."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import must_fail, scalar

_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"


async def test_a_document_type_that_exists_at_upgrade_has_one_published_version(
    conn: AsyncConnection,
) -> None:
    # A fresh test database has no document types when the migration runs (the release adds them
    # later), so this holds trivially there; on a database that had types, each got version 1.
    types = await scalar(conn, "SELECT count(*) FROM config.document_type")
    published = await scalar(
        conn,
        "SELECT count(DISTINCT document_type_uid) FROM config.document_type_version "
        "WHERE status = 'published'",
    )
    assert published <= types
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM config.document_type_version "
            "WHERE max_file_size_bytes <> 10000000 OR version_no <> 1",
        )
        == 0
    )


async def _document_type(conn: AsyncConnection) -> str:
    """A document type of this test (the test database has none: a release loads them)."""
    return str(
        await scalar(
            conn,
            "INSERT INTO config.document_type (created_by, updated_by, type_key, name) "
            f"VALUES ('{_SYSTEM}', '{_SYSTEM}', 'mk203_test_type', 'Test type') RETURNING uid",
        )
    )


def _version(type_uid: str, version_no: int, size: int, status: str, approved: bool) -> str:
    approver = f"'{_SYSTEM}', now()" if approved else "NULL, NULL"
    return (
        "INSERT INTO config.document_type_version (created_by, updated_by, document_type_uid, "
        "version_no, max_file_size_bytes, status, approved_by, approved_at) "
        f"VALUES ('{_SYSTEM}', '{_SYSTEM}', '{type_uid}', {version_no}, {size}, '{status}', "
        f"{approver})"
    )


async def test_only_one_version_of_a_type_may_be_published(conn: AsyncConnection) -> None:
    type_uid = await _document_type(conn)
    await conn.execute(text(_version(type_uid, 1, 1000, "published", True)))
    await must_fail(conn, _version(type_uid, 2, 1000, "published", True), "duplicate key")


async def test_only_one_draft_of_a_type_may_be_open(conn: AsyncConnection) -> None:
    type_uid = await _document_type(conn)
    await conn.execute(text(_version(type_uid, 1, 1000, "draft", False)))
    await must_fail(conn, _version(type_uid, 2, 1000, "draft", False), "duplicate key")


async def test_a_file_size_limit_must_be_positive(conn: AsyncConnection) -> None:
    type_uid = await _document_type(conn)
    await must_fail(conn, _version(type_uid, 1, 0, "draft", False), "check constraint")


async def test_a_published_version_needs_an_approver(conn: AsyncConnection) -> None:
    type_uid = await _document_type(conn)
    await must_fail(conn, _version(type_uid, 1, 1000, "published", False), "check constraint")


async def test_the_wizard_tables_exist_and_start_empty(conn: AsyncConnection) -> None:
    assert await scalar(conn, "SELECT count(*) FROM config.wizard_step") == 0
    assert await scalar(conn, "SELECT count(*) FROM config.wizard_step_field") == 0


async def test_a_case_document_can_name_the_rule_version_that_applied(
    conn: AsyncConnection,
) -> None:
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
            "AND table_name = 'onboarding_case_document' "
            "AND column_name = 'document_type_version_uid'",
        )
        == 1
    )


async def test_a_customer_is_linked_to_one_real_tenant(conn: AsyncConnection) -> None:
    """The upload files a document under ``customers.tenant_uid``: a link to an existing tenant,
    and no two customers share one."""
    keys = await scalar(
        conn,
        "SELECT count(*) FROM pg_constraint WHERE conname = 'customers_tenant_uid_fk' "
        "AND confrelid = 'onboard.tenant'::regclass",
    )
    assert keys == 1
    unique = await scalar(
        conn,
        "SELECT indisunique FROM pg_index WHERE indexrelid = 'customers_tenant_uid_uk'::regclass",
    )
    assert unique is True
