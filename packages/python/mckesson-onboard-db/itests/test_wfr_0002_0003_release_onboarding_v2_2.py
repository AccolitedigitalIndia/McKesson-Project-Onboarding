# ruff: noqa: E501
"""WFR_0002 (flow v2.1 Steps 4 to 7, version 2) and WFR_0003 (the previous version is deleted).

An upgrade to the head of a database that already ran release 1 publishes version 2, retires
version 1, and then deletes version 1 when no onboarding runs it. A version that an onboarding runs
is kept (retired). The document owners reach the snapshot.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, scalar

from itests.test_wfr_0001_release_onboarding_v2_1 import (
    CURRENT,
    RELEASE_1,
    VERSIONS,
    _make_admin,
    _rebuild,
    _versions,
)

KEYS = "SELECT count(*) FROM config.workflow_step s JOIN config.workflow_version v ON v.uid = s.workflow_version_uid WHERE v.version_no = {n}"


async def _upgrade_with_release_1(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    await _make_admin(engine)
    alembic("downgrade", "PWLOGIN_0002")
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", RELEASE_1)
    assert [(r[0], r[1]) for r in await _versions(engine)] == [(1, "published")]


async def test_the_head_publishes_version_2_and_deletes_version_1(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _rebuild()
        await _upgrade_with_release_1(engine, monkeypatch)
        alembic("upgrade", "WFR_0003")  # their own revision: a later release does not change this
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(2, "published")]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 2
            assert await scalar(c, KEYS.format(n=1)) == 0, "the steps of version 1 are gone"
            assert await scalar(c, KEYS.format(n=2)) == 7
            snapshot = json.loads(
                await scalar(
                    c,
                    "SELECT definition_snapshot::text FROM config.workflow_version WHERE version_no = 2",
                )
            )
        assert snapshot["document_owners"]["w_9"] == "credit.specialist"
        assert snapshot["document_owners"]["attestation_letter"] == "technology.specialist"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_version_that_an_onboarding_runs_is_kept_retired(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _rebuild()
        await _upgrade_with_release_1(engine, monkeypatch)
        alembic("upgrade", "WFR_0002")
        async with engine.begin() as c:
            # an onboarding that runs version 1 (the least that the table accepts)
            await c.execute(text("SET session_replication_role = replica"))
            await c.execute(
                text(
                    "INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, workflow_version_uid, status, opportunity_id, customer_type_uid, owning_tenant_uid) "
                    "SELECT 'ffffffff-ffff-ffff-ffff-ffffffffffff', 'ffffffff-ffff-ffff-ffff-ffffffffffff', "
                    "'00000000-0000-0000-0000-000000020000', v.uid, 'active', 'OPP-IN-USE', (SELECT uid FROM config.customer_type LIMIT 1), '00000000-0000-0000-0000-000000020000' FROM config.workflow_version v WHERE v.version_no = 1"
                )
            )
            await c.execute(text("SET session_replication_role = origin"))
        alembic("upgrade", "WFR_0003")  # their own revision: a later release does not change this
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(1, "retired"), (2, "published")]
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM runtime.onboarding_case"))
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_without_the_flag_nothing_is_deleted(engine: AsyncEngine) -> None:
    await _rebuild()
    async with engine.connect() as c:
        assert (await c.execute(text(VERSIONS))).all() == []
