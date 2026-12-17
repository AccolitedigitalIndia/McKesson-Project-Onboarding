# ruff: noqa: E501
"""WFR_0002 (onboarding_v2_2, MPL-1061 AC12): the Sales review shows the lookup results, the
not-enriched marker and the missing fields.

The release publishes version 2 next to version 1 (a new release, not a replacement): cases keep the
version they started on, so the cases of version 1 keep their review as it was. Like the other
release tests, it wipes the throwaway database and rebuilds it afterwards.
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
    alembic("downgrade", revision_before("WFR_0001"))
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", "head")


async def test_the_release_publishes_version_2_next_to_version_1_and_makes_it_current(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_both(engine, monkeypatch)
        async with engine.connect() as c:
            rows = [tuple(r) for r in (await c.execute(text(VERSIONS))).all()]
            assert [(r[0], r[1]) for r in rows] == [(1, "published"), (2, "published")]
            assert await scalar(c, CURRENT) == 2
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_version_2_has_the_marker_facts_and_the_review_with_its_lines_and_version_1_does_not(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_both(engine, monkeypatch)
        async with engine.connect() as c:
            one = (await c.execute(text(SNAPSHOT), {"n": 1})).scalar_one()
            two = (await c.execute(text(SNAPSHOT), {"n": 2})).scalar_one()
        for needle in (
            "lookups_not_enriched",
            "NOT ENRICHED (a lookup did not answer)",
            "LexisNexis result",
            "HIBCC result",
            "NPI registry result",
            "Missing fields",
            "contact_email_valid",
            "Release stopped: the contact email is missing or not valid",
            '"rule": "contact_email"',
        ):
            assert needle in two, needle
            assert needle not in one, f"version 1 is frozen: {needle}"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
