"""Migration MK203_0001: the versioned intake and document upload settings tables."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import column, must_fail, scalar


async def test_the_upload_settings_start_with_one_current_default_version(
    conn: AsyncConnection,
) -> None:
    assert (
        await scalar(conn, "SELECT count(*) FROM config.document_upload_settings WHERE is_current")
        == 1
    )
    assert (
        await scalar(
            conn, "SELECT max_file_bytes FROM config.document_upload_settings WHERE is_current"
        )
        == 10_000_000
    )
    types = await column(
        conn,
        "SELECT unnest(allowed_content_types) "
        "FROM config.document_upload_settings WHERE is_current",
    )
    assert "application/pdf" in types


async def test_only_one_upload_settings_version_may_be_current(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO config.document_upload_settings "
        "(version_no, max_file_bytes, allowed_content_types, is_current, created_by, updated_by) "
        "VALUES (99, 1000, ARRAY['application/pdf'], true, "
        "'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff')",
        "duplicate key",
    )


async def test_a_file_size_limit_must_be_positive(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO config.document_upload_settings "
        "(version_no, max_file_bytes, allowed_content_types, is_current, created_by, updated_by) "
        "VALUES (98, 0, ARRAY['application/pdf'], false, "
        "'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff')",
        "check constraint",
    )


async def test_the_intake_settings_table_exists_and_starts_empty(conn: AsyncConnection) -> None:
    assert await scalar(conn, "SELECT count(*) FROM config.intake_settings") == 0
