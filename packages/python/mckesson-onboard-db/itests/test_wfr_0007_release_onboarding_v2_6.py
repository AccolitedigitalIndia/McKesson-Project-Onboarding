# ruff: noqa: E501
"""WFR_0007 (onboarding_v2_6, flow v2.3 of the playback page): the shell account request goes out as a
Salesforce call, no approvals in Step 3, MDM without GPO, signing tasks per signer persona, Technology and
Customer Success get a send, and the Sales tasks of Step 1 carry a task payload.

The release publishes version 6 and retires version 5 (a replacement, ``--replaces 5``): cases keep the
version they started on, so the cases of version 5 keep their flow as it was. Like the other release tests,
it wipes the throwaway database and rebuilds it afterwards.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, revision_before, scalar

from itests.test_wfr_0001_release_onboarding_v2_1 import (
    CURRENT,
    VERSIONS,
    _make_admin,
    _rebuild,
)

SNAPSHOT = (
    "SELECT v.definition_snapshot::text FROM config.workflow_version v "
    "JOIN config.workflow w ON w.uid = v.workflow_uid "
    "WHERE w.workflow_key = 'onboarding_v2' AND v.version_no = :n"
)


async def _release_all(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    await _make_admin(engine)
    alembic("downgrade", revision_before("WFR_0001"))  # releases 1 to 6 run again, then WFR_0007
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", "WFR_0007")


async def test_the_release_publishes_version_6_and_retires_version_5_and_makes_it_current(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_all(engine, monkeypatch)
        async with engine.connect() as c:
            rows = [tuple(r) for r in (await c.execute(text(VERSIONS))).all()]
            assert [(r[0], r[1]) for r in rows] == [
                (2, "retired"),
                (3, "retired"),
                (4, "retired"),
                (5, "retired"),
                (6, "published"),
            ]
            assert await scalar(c, CURRENT) == 6
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_version_6_has_the_v2_3_flow_and_version_5_does_not(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_all(engine, monkeypatch)
        async with engine.connect() as c:
            old = (await c.execute(text(SNAPSHOT), {"n": 5})).scalar_one()
            new = (await c.execute(text(SNAPSHOT), {"n": 6})).scalar_one()
        for needle in (
            "salesforce.request_account_number",
            "technology.send_setup_info",
            "customer_success.send_setup_info",
            "intake_all_done",
            "mandatory_fields_missing",
        ):
            assert needle in new, needle
        for needle in (
            "technology.send_setup_info",
            "customer_success.send_setup_info",
            "intake_all_done",
        ):
            assert needle not in old, f"version 5 is frozen: {needle}"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
