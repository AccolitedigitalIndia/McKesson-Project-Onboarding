# ruff: noqa: E501
"""WFR_0006 (onboarding_v2_5, MPL-1061 AC12 and MPL-1083 AC5-AC6): the Sales review shows the lookup
results, the not-enriched marker and the missing fields, and the contact email is checked before
the release.

The release publishes version 5 and retires version 4 (a new release, not a replacement; WFR_0003 has
deleted version 1 and WFR_0004 retired version 2): cases keep the version they started on, so the
cases of version 3 keep their review as it was. Like the other release tests, it wipes the throwaway database and rebuilds it
afterwards.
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


async def _release_both(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    await _make_admin(engine)
    alembic("downgrade", revision_before("WFR_0001"))  # releases 1 to 5 run again, then WFR_0006
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", "WFR_0006")  # this test is about release 5: WFR_0007 (version 6) follows it


async def test_the_release_publishes_version_5_and_retires_version_4_and_makes_it_current(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_both(engine, monkeypatch)
        async with engine.connect() as c:
            rows = [tuple(r) for r in (await c.execute(text(VERSIONS))).all()]
            assert [(r[0], r[1]) for r in rows] == [
                (2, "retired"),
                (3, "retired"),
                (4, "retired"),
                (5, "published"),
            ]
            assert await scalar(c, CURRENT) == 5
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_version_5_has_the_marker_facts_and_the_review_with_its_lines_and_version_4_does_not(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_both(engine, monkeypatch)
        async with engine.connect() as c:
            old = (await c.execute(text(SNAPSHOT), {"n": 4})).scalar_one()
            new = (await c.execute(text(SNAPSHOT), {"n": 5})).scalar_one()
        for needle in (
            "lookups_not_enriched",
            "NOT ENRICHED (a lookup did not answer)",
            "LexisNexis result",
            "HIBCC result",
            "NPI registry result",
            "Missing fields",
            "contact_email_valid",
            "Release stopped: the contact email is missing or not valid",
            "contact_email.check",
        ):
            assert needle in new, needle
            assert needle not in old, f"version 4 is frozen: {needle}"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
