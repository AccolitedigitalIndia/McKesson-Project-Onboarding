# ruff: noqa: E501
"""WFR_0005 (flow v2.2 Steps 1 to 4, version 4) on top of the earlier releases.

A database that ran the earlier releases ends with version 4 published and current, and version 3
(the previous release, flow v2.1 Steps 4 to 7) retired. The snapshot is the flow of the document:
one intake step per external team, the team review with the signing steps, the order block (S05)
and the first order (S06); the old Documents step (S04) is gone. The reference rows version 4 needs
(the documents the customer signs, the DocuSign checks) are in the release or in WFV22_0001.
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
    _make_admin,
    _rebuild,
    _versions,
)


async def test_the_head_publishes_version_4_and_retires_version_3(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _rebuild()
        await _make_admin(engine)
        alembic("downgrade", "PWLOGIN_0002")
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE_1)
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (2, "retired"),
            (3, "retired"),
            (4, "published"),
        ]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 4
            snapshot = json.loads(
                await scalar(
                    c,
                    "SELECT definition_snapshot::text FROM config.workflow_version WHERE version_no = 4",
                )
            )
            documents = {
                r[0]
                for r in (
                    await c.execute(
                        text(
                            "SELECT type_key FROM config.document_type WHERE type_key IN "
                            "('ach_form', 'gpo_enrollment_form', 'declaration_merck', 'declaration_pfizer')"
                        )
                    )
                ).all()
            }
            actions = (
                await c.execute(
                    text(
                        "SELECT action_type FROM config.event_prerequisite_action WHERE action_type = 'complete_tasks'"
                    )
                )
            ).all()
            roles = {
                r[0]
                for r in (
                    await c.execute(
                        text(
                            "SELECT group_name FROM onboard.auth_group WHERE group_name LIKE 'external.%'"
                        )
                    )
                ).all()
            }
        codes = [s["code"] for s in snapshot["steps"]]
        assert codes == [
            "S01",
            "S02",
            "S03",
            "S31",
            "S32",
            "S41",
            "S42",
            "S43",
            "S44",
            "S45",
            "S46",
            "S47",
            "S48",
            "S05",
            "S06",
        ]
        assert "S04" not in codes and "S07" not in codes
        facts = {f["fact_key"] for f in snapshot["facts"]}
        assert {"gate_open", "cr_signed", "gpo_signed", "lift_ready", "handover_done"} <= facts
        assert "documents_complete" not in facts  # the step of the documents went away
        assert documents == {
            "ach_form",
            "gpo_enrollment_form",
            "declaration_merck",
            "declaration_pfizer",
        }
        assert actions, (
            "the complete_tasks action (WFV22_0001) is allowed, and used by the signing steps"
        )
        assert {"external.licensing_compliance", "external.accounts_payable"} <= roles
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_without_an_administrator_the_release_is_recorded_but_loads_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The case of a database with no active portal.admin at deploy time: the revision records
    itself (the head is reached), and the retry Job loads the releases once an administrator exists."""
    try:
        await _rebuild()
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("downgrade", "PWLOGIN_0002")
        alembic("upgrade", "head")
        assert await _versions(engine) == []
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
