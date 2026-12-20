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
    ADMIN,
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


_PREVIOUS = "WFV22_0001"  # the revision before WFR_0005
_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_NOT_BUSINESS = {
    "uid",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
    "approved_by",
    "approved_at",
}


async def _chain_to_version_3(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """A database as dev has it before this release: an administrator, flow versions 1 to 3 released."""
    await _rebuild()
    await _make_admin(engine)
    alembic("downgrade", "PWLOGIN_0002")
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", "WFR_0004")


async def test_without_the_flag_the_revision_is_recorded_and_loads_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _rebuild()
        await _make_admin(engine)
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        alembic("downgrade", _PREVIOUS)
        alembic("upgrade", "head")
        assert await _versions(engine) == []
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == "WFR_0005"
            assert (
                await scalar(
                    c, "SELECT count(*) FROM config.document_type WHERE type_key = 'ach_form'"
                )
                == 0
            )
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_second_upgrade_after_a_downgrade_changes_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _chain_to_version_3(engine, monkeypatch)
        alembic("upgrade", "head")
        first = await _versions(engine)
        assert [(r[0], r[1]) for r in first] == [(2, "retired"), (3, "retired"), (4, "published")]
        alembic(
            "downgrade", _PREVIOUS
        )  # does nothing to the data: a published version cannot be withdrawn
        alembic("upgrade", "head")  # already_published: skipped
        assert await _versions(engine) == first
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_the_retry_job_loads_version_4_once_an_administrator_exists(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """workflow-release-retry.yaml: `alembic stamp <retry_from>` then `alembic upgrade head`. Every release skipped
    for the same reason is not re-run (only WFR_0005 is), and version 4 is complete without them."""
    try:
        await _rebuild()
        alembic("downgrade", "PWLOGIN_0002")
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", "head")  # no administrator: every release is recorded, none is loaded
        assert await _versions(engine) == []
        await _make_admin(engine)
        alembic("stamp", _PREVIOUS)
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(4, "published")]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 4
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_case_pinned_to_version_3_keeps_it_when_version_3_is_retired(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _chain_to_version_3(engine, monkeypatch)
        async with engine.begin() as c:
            await c.execute(text("SET session_replication_role = replica"))
            await c.execute(
                text(
                    "INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, workflow_version_uid, status, opportunity_id, customer_type_uid, owning_tenant_uid) "
                    "SELECT :s, :s, '00000000-0000-0000-0000-000000020000', v.uid, 'active', 'OPP-PINNED-V3', (SELECT uid FROM config.customer_type LIMIT 1), '00000000-0000-0000-0000-000000020000' "
                    "FROM config.workflow_version v WHERE v.version_no = 3"
                ),
                {"s": _SYSTEM},
            )
            await c.execute(text("SET session_replication_role = origin"))
        alembic("upgrade", "head")
        async with engine.connect() as c:
            row = (
                await c.execute(
                    text(
                        "SELECT v.version_no, v.status, v.definition_snapshot IS NOT NULL "
                        "FROM runtime.onboarding_case k JOIN config.workflow_version v ON v.uid = k.workflow_version_uid "
                        "WHERE k.opportunity_id = 'OPP-PINNED-V3'"
                    )
                )
            ).one()
            assert tuple(row) == (3, "retired", True)
            assert await scalar(c, CURRENT) == 4
    finally:
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM runtime.onboarding_case"))
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_draft_made_by_a_person_with_the_same_number_is_never_loaded_into(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Configurator numbers a new draft max+1, so an editor may already hold version 4."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status) "
                    "SELECT :a, :a, w.uid, 4, 'draft' FROM config.workflow w WHERE w.workflow_key = 'onboarding_v2'"
                ),
                {"a": ADMIN},
            )
        alembic(
            "upgrade", "head"
        )  # no error: the revision records itself (it logs reason=draft_not_ours)
        rows = await _versions(engine)
        assert [(r[0], r[1]) for r in rows] == [(2, "retired"), (3, "published"), (4, "draft")]
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == "WFR_0005"
            assert await scalar(c, CURRENT) == 3
            assert (
                await scalar(
                    c,
                    "SELECT created_by::text FROM config.workflow_version WHERE version_no = 4",
                )
                == ADMIN
            )
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM config.workflow_step s JOIN config.workflow_version v "
                    "ON v.uid = s.workflow_version_uid WHERE v.version_no = 4",
                )
                == 0
            ), "nothing was loaded into the person's draft"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def _insert_version_4_draft(engine: AsyncEngine, created_by: str | None) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO config.workflow_version (created_by, updated_by, workflow_uid, version_no, status) "
                "SELECT :a, :a, w.uid, 4, 'draft' FROM config.workflow w WHERE w.workflow_key = 'onboarding_v2'"
            ),
            {"a": created_by},
        )


async def _steps_of_version_4(engine: AsyncEngine) -> int:
    async with engine.connect() as c:
        return int(
            await scalar(
                c,
                "SELECT count(*) FROM config.workflow_step s JOIN config.workflow_version v "
                "ON v.uid = s.workflow_version_uid WHERE v.version_no = 4",
            )
        )


async def test_a_draft_the_system_made_earlier_is_loaded_and_published(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retry over a draft the release itself began (created by the system user) must still load: only a
    person's draft is protected."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        await _insert_version_4_draft(engine, _SYSTEM)
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (2, "retired"),
            (3, "retired"),
            (4, "published"),
        ]
        assert await _steps_of_version_4(engine) > 0
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_once_the_persons_draft_is_removed_the_retry_loads_version_4(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The remedy in the log line: delete (or renumber) the draft, then run the retry Job
    (`alembic stamp WFV22_0001`, `alembic upgrade head`)."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        await _insert_version_4_draft(engine, ADMIN)
        alembic("upgrade", "head")  # skipped: draft_not_ours
        assert await _steps_of_version_4(engine) == 0
        async with engine.begin() as c:
            await c.execute(text("DELETE FROM config.workflow_version WHERE version_no = 4"))
        alembic("stamp", _PREVIOUS)
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (2, "retired"),
            (3, "retired"),
            (4, "published"),
        ]
        assert await _steps_of_version_4(engine) > 0
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_persons_draft_is_protected_before_the_approver_is_looked_up(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flag is set, a person's draft 4 exists and no administrator is active any more: the revision
    records itself and the draft is untouched (draft_not_ours is checked first)."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        await _insert_version_4_draft(engine, ADMIN)
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid = :u"), {"u": ADMIN}
            )
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (2, "retired"),
            (3, "published"),
            (4, "draft"),
        ]
        assert await _steps_of_version_4(engine) == 0
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_version_4_row_with_no_creator_is_not_ours_and_is_never_loaded_into(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """created_by is nullable: a draft with no creator is treated like a person's (documented in the revision)."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        await _insert_version_4_draft(engine, None)
        alembic("upgrade", "head")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (2, "retired"),
            (3, "published"),
            (4, "draft"),
        ]
        assert await _steps_of_version_4(engine) == 0
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def _reference_rows(engine: AsyncEngine) -> dict[str, list[str]]:
    """The business columns of the reference tables a release writes (no uid, no audit columns, no foreign key)."""
    tables = {
        "queue": "config.queue",
        "event_definition": "config.event_definition",
        "document_type": "config.document_type",
        "notification_template": "config.notification_template",
        "data_field": "config.data_field",
        "reason_code": "config.reason_code",
    }
    out: dict[str, list[str]] = {}
    async with engine.connect() as c:
        for name, table in tables.items():
            schema, short = table.split(".")
            columns = [
                r[0]
                for r in (
                    await c.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = :s AND table_name = :t"
                        ),
                        {"s": schema, "t": short},
                    )
                ).all()
            ]
            excluded = sorted(x for x in columns if x in _NOT_BUSINESS or x.endswith("_uid"))
            if name == "event_definition":
                excluded.append("description")  # documentation only: a release never rewrites it
            # statuses are a set: DOCT_0001 appends 'rejected' to an existing row, a release lists it in place
            sql = (
                "SELECT (to_jsonb(t) - CAST(:ex AS text[]) || "
                "jsonb_build_object('statuses', (SELECT coalesce(jsonb_agg(x ORDER BY x), 'null'::jsonb) FROM unnest(t.statuses) x)))::text "
                f"FROM {table} t"
                if name == "event_definition"
                else f"SELECT (to_jsonb(t) - CAST(:ex AS text[]))::text FROM {table} t"
            )
            rows = (await c.execute(text(sql), {"ex": excluded})).all()  # noqa: S608
            out[name] = sorted(r[0] for r in rows)
        out["event_prerequisite_action"] = sorted(
            r[0]
            for r in (
                await c.execute(
                    text(
                        "SELECT jsonb_build_array(d.event_type, a.position, a.action_type, a.params, a.enabled, a.status)::text "
                        "FROM config.event_prerequisite_action a JOIN config.event_definition d ON d.uid = a.event_definition_uid"
                    )
                )
            ).all()
        )
    return out


async def test_every_row_version_4_defines_is_in_a_database_that_had_the_earlier_releases(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release only adds what is missing. Every reference row version 4 defines (its folder is self-contained)
    must exist, with the same business values, in a database that had versions 1 to 3 before: a row missing
    here is one version 4 changed and an existing database would never receive. Rows only the older database
    has (events of the steps version 4 dropped) stay: a release never deletes reference data."""
    try:
        await _chain_to_version_3(engine, monkeypatch)
        alembic("upgrade", "head")
        upgraded = await _reference_rows(engine)

        await _rebuild()
        await _make_admin(engine)
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "false")
        alembic("downgrade", "PWLOGIN_0002")
        alembic("upgrade", _PREVIOUS)
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", "head")
        fresh = await _reference_rows(engine)

        for table, rows in fresh.items():
            missing = sorted(set(rows) - set(upgraded[table]))
            assert not missing, (
                f"{table}: version 4 defines rows an upgraded database does not have: {missing[:3]}"
            )
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
