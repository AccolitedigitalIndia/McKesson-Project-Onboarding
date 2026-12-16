# ruff: noqa: E501
"""Workflow releases: WFR_0001 (flow v2.1) and the revisions the generator writes after it.

A release loads and publishes a version of ``onboarding_v2`` only when ``APPLY_WORKFLOW_RELEASES`` is
true (the migrate Job sets it), and an existing admin (role ``portal.admin``) approves it: no user is
created. A published version cannot be deleted, so every test that loads one wipes the throwaway
database and rebuilds it afterwards.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from mckesson_db import workflow_release as wr
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import (
    MODULE_ROOT,
    PS_TENANT,
    alembic,
    link_tenant,
    revision_before,
    scalar,
    wipe_database,
)

ADMIN = "00000000-0000-0000-0099-000000000001"
VERSIONS = (
    "SELECT v.version_no, v.status, v.snapshot_sha256, v.approved_by FROM config.workflow_version v "
    "JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = 'onboarding_v2' ORDER BY 1"
)
CURRENT = (
    "SELECT v.version_no FROM config.workflow_current_version cv "
    "JOIN config.workflow w ON w.uid = cv.workflow_uid "
    "JOIN config.workflow_version v ON v.uid = cv.workflow_version_uid WHERE w.workflow_key = 'onboarding_v2'"
)
USERS = 'SELECT count(*) FROM onboard."user"'
# These tests are about WFR_0001 itself: they upgrade to it, not to head, so a release after it
# (WFR_0002 and later; see test_wfr_0002_release_onboarding_v2_2.py) does not change what they check.
RELEASE = "WFR_0001"


def _head() -> str:
    """The newest revision: a recorded release is followed by any later migration."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    return str(ScriptDirectory.from_config(config).get_current_head())


async def _rebuild() -> None:
    """Back to a clean database at head (the flag unset, so the release is skipped)."""
    await wipe_database()
    alembic("upgrade", "head")


async def _versions(engine: AsyncEngine) -> list[tuple[object, ...]]:
    async with engine.connect() as c:
        return [tuple(r) for r in (await c.execute(text(VERSIONS))).all()]


async def _make_admin(engine: AsyncEngine) -> None:
    """An active internal user with the portal.admin role: the approver a release looks up."""
    async with engine.begin() as c:
        await c.execute(
            text(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
                "VALUES (:u, 'internal', 'test.admin@example.invalid', 'Test admin', 'active')"
            ),
            {"u": ADMIN},
        )
        await link_tenant(c, ADMIN, PS_TENANT)
        await c.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = 'portal.admin'"
            ),
            {"u": ADMIN, "t": PS_TENANT},
        )


async def _release_v1(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    await _make_admin(engine)
    alembic("downgrade", revision_before("WFR_0001"))
    monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
    alembic("upgrade", RELEASE)


@pytest.mark.parametrize("flag", [None, "", "false", "0"])
async def test_it_does_nothing_unless_the_flag_is_true(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, flag: str | None
) -> None:
    try:
        await _make_admin(engine)
        alembic("downgrade", revision_before("WFR_0001"))
        if flag is None:
            monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        else:
            monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", flag)
        alembic("upgrade", RELEASE)
        assert await _versions(engine) == []
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM config.customer_type") == 0
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_the_flag_loads_and_publishes_version_1_in_any_environment_without_creating_a_user(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        monkeypatch.setenv("ENVIRONMENT", "prod")  # production gets it too
        await _make_admin(engine)
        async with engine.connect() as c:
            users_before = await scalar(c, USERS)
        alembic("downgrade", revision_before("WFR_0001"))
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE)
        rows = await _versions(engine)
        assert len(rows) == 1
        version_no, status, sha, approved_by = rows[0]
        assert (version_no, status) == (1, "published")
        assert isinstance(sha, bytes | memoryview) and len(bytes(sha)) == 32  # SHA-256
        assert str(approved_by) == ADMIN  # the existing admin approved it
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM config.customer_type") == 5
            assert await scalar(c, "SELECT count(*) FROM config.workflow_for_customer_type") == 5
            assert await scalar(c, CURRENT) == 1
            assert await scalar(c, USERS) == users_before  # a release creates no user
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        monkeypatch.delenv("ENVIRONMENT", raising=False)
        await _rebuild()


async def test_without_an_admin_the_release_is_skipped_and_a_retry_loads_it(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No approver: the deploy must not fail (it would roll back every other migration), so the release
    logs an error, loads nothing and is recorded; once an admin exists, a downgrade and upgrade loads it."""
    try:
        await (
            _rebuild()
        )  # no admin left behind by another test (PWLOGIN_0002 creates one when seeded)
        before = revision_before("WFR_0001")
        alembic("downgrade", before)
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE)  # no error
        assert await _versions(engine) == []
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == RELEASE
            assert await scalar(c, "SELECT count(*) FROM config.customer_type") == 0
        await _make_admin(engine)
        alembic("downgrade", before)
        alembic("upgrade", RELEASE)
        rows = await _versions(engine)
        assert [(r[0], r[1]) for r in rows] == [(1, "published")]
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_the_retry_job_path_stamps_back_and_upgrades_and_publishes_the_release(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """workflow-release-retry.yaml runs `alembic stamp <retry_from>` then `alembic upgrade head`."""
    try:
        await (
            _rebuild()
        )  # no admin left behind by another test (PWLOGIN_0002 creates one when seeded)
        before = revision_before("WFR_0001")
        alembic("downgrade", before)
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE)  # no admin: skipped and recorded
        assert await _versions(engine) == []
        await _make_admin(engine)
        alembic("stamp", before)  # moves the pointer only: no downgrade runs
        alembic("upgrade", RELEASE)
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(1, "published")]
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == RELEASE
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_fresh_dev_database_creates_the_admin_and_publishes_the_release_in_one_upgrade(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deploy path of dev/QA: PWLOGIN_0002 lists the first administrator, WFR_0001 uses it as approver."""
    try:
        await wipe_database()
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE, environment="dev", seed=True)
        rows = await _versions(engine)
        assert [(r[0], r[1]) for r in rows] == [(1, "published")]
        async with engine.connect() as c:
            admin = await scalar(
                c,
                'SELECT u.uid FROM onboard."user" u JOIN onboard.user_group g ON g.user_uid = u.uid '
                "JOIN onboard.auth_group a ON a.uid = g.group_uid WHERE a.group_name = 'portal.admin' "
                "AND u.status = 'active' ORDER BY u.created_at LIMIT 1",
            )
        assert str(rows[0][3]) == str(admin)
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_database_that_lost_the_system_user_gets_it_back_and_the_release_publishes(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dev lost the system user (migration 0003 makes it): every row the release writes names it as author, so the
    first insert broke the foreign key and rolled the whole upgrade back. The release now restores it."""
    system_user = wr.SYSTEM_USER
    try:
        await wipe_database()
        alembic("upgrade", "PWLOGIN_0002", environment="dev", seed=True)  # the admin comes with it
        async with engine.begin() as c:
            await c.execute(
                text("DELETE FROM onboard.user_tenant WHERE user_uid = :u"), {"u": system_user}
            )
            await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": system_user})
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE, environment="dev", seed=True)
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(1, "published")]
        async with engine.connect() as c:
            row = (
                await c.execute(
                    text('SELECT user_type, status FROM onboard."user" WHERE uid = :u'),
                    {"u": system_user},
                )
            ).one()
            assert tuple(row) == ("internal", "disabled")
            assert (
                await scalar(
                    c,
                    f"SELECT count(*) FROM onboard.user_tenant WHERE user_uid = '{system_user}'",
                )
                == 2
            )
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_running_it_again_changes_nothing_and_a_downgrade_keeps_the_workflow(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _release_v1(engine, monkeypatch)
        first = await _versions(engine)
        alembic("downgrade", revision_before("WFR_0001"))  # does nothing to the data
        assert await _versions(engine) == first
        alembic("upgrade", RELEASE)  # already published: skipped, no error
        assert await _versions(engine) == first
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_release_never_overwrites_reference_data_that_already_exists(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _make_admin(engine)
        alembic("downgrade", revision_before("WFR_0001"))
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO config.customer_type (created_by, updated_by, customer_type_key, name) "
                    "VALUES (:s, :s, 'gpo', 'Renamed in QA')"
                ),
                {"s": wr.SYSTEM_USER},
            )
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", RELEASE)
        async with engine.connect() as c:
            assert (
                await scalar(
                    c, "SELECT name FROM config.customer_type WHERE customer_type_key = 'gpo'"
                )
                == "Renamed in QA"
            )
            assert await scalar(c, "SELECT count(*) FROM config.customer_type") == 5
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


def _local_scripts_for_version_2(tmp_path: Path) -> Path:
    """A copy of the local scripts that builds version 2 (what a developer edits before releasing it)."""
    source = tmp_path / "source"
    shutil.copytree(wr.DEFAULT_SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
    script = next((source / "v2").glob("100_*.sql"))
    sql = script.read_text(encoding="utf-8")
    # whatever version the scripts build now (they move on with each release), as version 2
    sql = re.sub(r"version_no\s*=\s*\d+\b", "version_no = 2", sql)
    sql = re.sub(r"w\.uid, \d+, 'draft'", "w.uid, 2, 'draft'", sql)
    script.write_text(sql, encoding="utf-8", newline="\n")
    return source


def _run_revision(sync_conn: Connection, revision_file: Path) -> None:
    spec = importlib.util.spec_from_file_location("generated_release", revision_file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with Operations.context(MigrationContext.configure(sync_conn)):
        module.upgrade()


async def _release_v2(
    engine: AsyncEngine, tmp_path: Path, *, replaces: int | None
) -> list[tuple[object, ...]]:
    migrations = tmp_path / "migrations"
    (migrations / "versions").mkdir(parents=True)
    _, revision_file = wr.generate(
        workflow_key="onboarding_v2",
        version=2,
        name="onboarding_v2_2",
        replaces=replaces,
        source=_local_scripts_for_version_2(tmp_path),
        migrations_dir=migrations,
        down_revision="WFR_0001",
    )
    async with engine.begin() as c:
        await c.run_sync(_run_revision, revision_file)
    return await _versions(engine)


async def test_a_release_in_a_new_sprint_keeps_the_old_snapshot_published(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    try:
        await _release_v1(engine, monkeypatch)
        rows = await _release_v2(engine, tmp_path, replaces=None)
        assert [(r[0], r[1]) for r in rows] == [(1, "published"), (2, "published")]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 2
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


async def test_a_fix_in_the_same_sprint_retires_the_old_snapshot_and_keeps_its_row(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    try:
        await _release_v1(engine, monkeypatch)
        before = (await _versions(engine))[0]
        rows = await _release_v2(engine, tmp_path, replaces=1)
        assert [(r[0], r[1]) for r in rows] == [(1, "retired"), (2, "published")]
        assert rows[0][2:] == before[2:]  # the old snapshot is untouched: same hash, same approver
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 2
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


# ---------------------------------------------------------------- WFR_0002 (Step 2 timers)
S02_ACTIONS = (
    "SELECT a->>'action_type', a->'params'->>'title', a->'params'->>'role' "
    "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid, "
    "jsonb_array_elements(v.definition_snapshot->'steps') s, jsonb_array_elements(s->'actions') a "
    "WHERE w.workflow_key = 'onboarding_v2' AND s->>'code' = 'S02' AND v.version_no = {version} "
    "ORDER BY (a->>'position')::int"
)
TEAM_LEAD_TASKS = (
    "48 hours, no sign-in: reach out to the customer",
    "The invitation bounced: correct the address in Salesforce, then send it again",
    "72 hours: the invitation link is locked out. Resend it, or terminate the case",
)


async def test_wfr_0002_publishes_version_2_with_team_lead_tasks_and_no_customer_email(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _make_admin(engine)
        alembic("downgrade", revision_before("WFR_0001"))
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", "WFR_0002")  # its own revision: a later release does not change this
        assert [(r[0], r[1]) for r in await _versions(engine)] == [(1, "retired"), (2, "published")]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 2
            v2 = [tuple(r) for r in (await c.execute(text(S02_ACTIONS.format(version=2)))).all()]
            v1 = [tuple(r) for r in (await c.execute(text(S02_ACTIONS.format(version=1)))).all()]
        assert "send_notice" not in [kind for kind, _, _ in v2]  # no email to the customer
        roles = {title: role for kind, title, role in v2 if kind == "create_task"}
        for title in TEAM_LEAD_TASKS:
            assert roles[title] == "onboarding.team_lead", title
        # the retired version keeps what it was: the email and the specialist's task
        assert "send_notice" in [kind for kind, _, _ in v1]
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


# ---------------------------------------------------------------- WFR_0003 (round robin)
ROUND_ROBIN = (
    "SELECT a->'params'->>'title', a->'params'->>'role', a->'params'->>'assign_round_robin' "
    "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid, "
    "jsonb_array_elements(v.definition_snapshot->'steps') s, jsonb_array_elements(s->'actions') a "
    "WHERE w.workflow_key = 'onboarding_v2' AND s->>'code' = 'S02' AND v.version_no = {version} "
    "AND a->>'action_type' = 'create_task'"
)
ROUND_ROBIN_TASKS = (
    "48 hours, no sign-in: reach out to the customer",
    "The invitation call failed: retry it, or terminate the case",
    "The invitation bounced: correct the address in Salesforce, then send it again",
    "72 hours: the invitation link is locked out. Resend it, or terminate the case",
)


async def test_wfr_0003_gives_the_invitation_tasks_round_robin_and_keeps_version_2(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _make_admin(engine)
        alembic("downgrade", revision_before("WFR_0001"))
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", "WFR_0003")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (1, "retired"),
            (2, "retired"),
            (3, "published"),
        ]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 3
            v3 = {
                t: (r, p)
                for t, r, p in (await c.execute(text(ROUND_ROBIN.format(version=3)))).all()
            }
            v2 = {
                t: (r, p)
                for t, r, p in (await c.execute(text(ROUND_ROBIN.format(version=2)))).all()
            }
        for title in ROUND_ROBIN_TASKS:
            # the Team Lead is who it goes to when nobody holds the Onboarding Specialist role
            assert v3[title] == ("onboarding.team_lead", "onboarding.specialist"), title
        assert all(pool is None for _, pool in v2.values()), "version 2 is as it was released"
        # the column a task is given to a person in exists once the release has run
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
                    "AND table_name = 'task' AND column_name = 'for_user_uid'",
                )
                == 1
            )
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()


# ---------------------------------------------------------------- WFR_0004 (the case owner)
OWNER_PICK = (
    "SELECT a->'params'->>'role', a->'params'->>'auto_assign_owner' "
    "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid, "
    "jsonb_array_elements(v.definition_snapshot->'steps') s, jsonb_array_elements(s->'actions') a "
    "WHERE w.workflow_key = 'onboarding_v2' AND s->>'code' = 'S02' AND v.version_no = {version} "
    "AND a->>'action_type' = 'create_task' AND a->'params'->>'title' LIKE 'Assign the case%'"
)


async def test_wfr_0004_lets_the_system_pick_the_case_owner_and_keeps_version_3(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    try:
        await _make_admin(engine)
        alembic("downgrade", revision_before("WFR_0001"))
        monkeypatch.setenv("APPLY_WORKFLOW_RELEASES", "true")
        alembic("upgrade", "WFR_0004")
        assert [(r[0], r[1]) for r in await _versions(engine)] == [
            (1, "retired"),
            (2, "retired"),
            (3, "retired"),
            (4, "published"),
        ]
        async with engine.connect() as c:
            assert await scalar(c, CURRENT) == 4
            v4 = (await c.execute(text(OWNER_PICK.format(version=4)))).one()
            v3 = (await c.execute(text(OWNER_PICK.format(version=3)))).one()
        # the Team Lead is who picks when nobody holds the Onboarding Specialist role
        assert tuple(v4) == ("onboarding.team_lead", "onboarding.specialist")
        assert tuple(v3) == ("onboarding.team_lead", None), "version 3 is as it was released"
    finally:
        monkeypatch.delenv("APPLY_WORKFLOW_RELEASES", raising=False)
        await _rebuild()
