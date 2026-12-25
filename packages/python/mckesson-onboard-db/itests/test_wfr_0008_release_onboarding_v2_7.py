# ruff: noqa: E501
"""WFR_0008 (onboarding_v2_7, flow v2.4 of the playback page): the Credit decline offers Cancel and Pause
(Continue only when the override setting is on), GPO enrollment waits for the HIN and the classified intake,
Technology and Customer Success start after Credit with a read-only task, the test order, first order and
hand-over are gone, and the GPO specialist closes the case with ``command_center.onboarding.closed``.

The release publishes version 7 and retires version 6 (a replacement, ``--replaces 6``): cases keep the
version they started on, so the cases of version 6 keep their flow as it was. Like the other release tests,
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
    alembic("downgrade", revision_before("WFR_0001"))  # releases 1 to 7 run again, then WFR_0008
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", "WFR_0008")


async def test_the_release_publishes_version_7_and_retires_version_6_and_makes_it_current(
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
                (6, "retired"),
                (7, "published"),
            ]
            assert await scalar(c, CURRENT) == 7
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_version_7_has_the_v2_4_flow_and_version_6_does_not(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_all(engine, monkeypatch)
        async with engine.connect() as c:
            old = (await c.execute(text(SNAPSHOT), {"n": 6})).scalar_one()
            new = (await c.execute(text(SNAPSHOT), {"n": 7})).scalar_one()
        for needle in (
            "credit_decline_override_enabled",
            "tech_ready",
            "case_closed",
            "command_center.onboarding.closed",
            "Close the case",
            "Customer Success: read the customer",
        ):
            assert needle in new, needle
        for needle in (
            "credit_decline_override_enabled",
            "tech_ready",
            "case_closed",
            "command_center.onboarding.closed",
        ):
            assert needle not in old, f"version 6 is frozen: {needle}"
        for needle in (
            "test_order_done",
            "first_order_placed",
            "handover_done",
            "cs_requested",
        ):
            assert needle not in new, f"version 7 no longer has {needle}"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_the_close_event_records_the_case_status_complete(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The event is a new global row: the release adds it and the decision it records."""
    try:
        await _release_all(engine, monkeypatch)
        async with engine.connect() as c:
            found = (
                await c.execute(
                    text(
                        "SELECT a.params::text FROM config.event_prerequisite_action a "
                        "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
                        "WHERE d.event_type = 'command_center.onboarding.closed' AND a.action_type = 'record_decision'"
                    )
                )
            ).scalars().all()
        assert len(found) == 1
        assert '"case_status"' in found[0] and '"complete"' in found[0]
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


ACTION_PARAMS = (
    "SELECT a.params::text FROM config.event_prerequisite_action a "
    "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
    "WHERE d.event_type = :e AND a.position = :p"
)


async def test_the_shared_event_actions_serve_both_versions_after_every_release(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Event actions are global and a release inserts them with DO NOTHING: a row an earlier
    release already wrote changes only through its own UPDATE. After releases 1 to 8 the signer
    tasks of version 6 and of version 7 are both closed, and the restarts forget the new events."""
    v6_credit = "Credit: sign the Credit documents (2 in one signing request)"
    v6_gpo = "GPO: sign the GPO documents (3 in one signing request)"
    v7_credit = "Signer: sign the Credit forms in DocuSign"
    v7_gpo = "Signer: sign the GPO forms in DocuSign"
    expected = {
        ("docusign.signature.checked", 3): v6_credit,
        ("docusign.signature.checked", 4): v6_gpo,
        ("docusign.signature.checked", 10): v7_credit,
        ("docusign.signature.checked", 11): v7_gpo,
        ("portal.credit_guarantee.declined", 1): v6_credit,
        ("portal.credit_guarantee.declined", 2): v7_credit,
        ("command_center.customer_data.corrected", 2): "command_center.customer_data.edit_%",
        ("command_center.credit.retry", 1): "command_center.credit.resolved",
        ("command_center.mdm.retry", 1): "command_center.mdm.resolved",
        ("command_center.gpo_enrol.retry", 1): "command_center.gpo_enrol.resolved",
        ("command_center.gpo_decl.retry", 1): "command_center.gpo_decl.resolved",
    }
    try:
        await _release_all(engine, monkeypatch)
        async with engine.connect() as c:
            for (event, position), needle in expected.items():
                params = (
                    await c.execute(text(ACTION_PARAMS), {"e": event, "p": position})
                ).scalar_one()
                assert needle in params, (event, position)
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
