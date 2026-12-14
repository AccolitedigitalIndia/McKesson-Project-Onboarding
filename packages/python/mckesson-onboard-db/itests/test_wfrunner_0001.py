"""WFRUNNER_0001: the wf_runner role and its permission exist in dev and qa, and nowhere else."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import HEAD, alembic, column, revision_before, scalar

_ROLE = "system.wf_runner"
_ROLE_PERMISSIONS = (
    "SELECT p.code FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
    "WHERE g.group_name = 'system.wf_runner' ORDER BY p.code"
)
_ROLE_ROWS = "SELECT count(*) FROM onboard.auth_group WHERE group_name = 'system.wf_runner'"
_PERMISSION_ROWS = "SELECT count(*) FROM onboard.auth_permission WHERE code = 'wf_runner.access'"


async def test_dev_and_qa_get_an_internal_role_holding_only_the_runner_permission(
    engine: AsyncEngine,
) -> None:
    try:
        for environment in ("dev", "qa"):
            alembic("downgrade", revision_before("WFRUNNER_0001"), environment=environment)
            alembic("upgrade", "head", environment=environment, seed=True)
            async with engine.connect() as c:
                assert await column(c, _ROLE_PERMISSIONS) == ["wf_runner.access"]
                assert (
                    await scalar(
                        c,
                        "SELECT role_type FROM onboard.auth_group "
                        "WHERE group_name = 'system.wf_runner'",
                    )
                    == "internal"
                )
    finally:  # leave the database as the other tests expect it: without the seeded role
        alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_other_environments_skip_it_and_still_record_the_revision(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
    try:
        alembic("upgrade", "head", environment="prod", seed=True)
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
            assert await scalar(c, _ROLE_ROWS) == 0
            assert await scalar(c, _PERMISSION_ROWS) == 0
    finally:
        alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_running_it_twice_changes_nothing_and_the_downgrade_removes_it(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
    alembic("upgrade", "head", environment="dev", seed=True)
    alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
    try:
        alembic("upgrade", "head", environment="dev", seed=True)
        async with engine.connect() as c:
            assert await scalar(c, _ROLE_ROWS) == 1
            assert await scalar(c, _PERMISSION_ROWS) == 1
        alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
        async with engine.connect() as c:
            assert await scalar(c, _ROLE_ROWS) == 0
            assert await scalar(c, _PERMISSION_ROWS) == 0
    finally:
        alembic("upgrade", "head", environment="dev")


async def test_the_downgrade_keeps_the_permission_another_role_was_given(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
    alembic("upgrade", "head", environment="dev", seed=True)
    try:
        async with (
            engine.begin() as c
        ):  # an administrator mapped it to another role in the admin UI
            await c.exec_driver_sql(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = 'portal.admin' AND p.code = 'wf_runner.access'"
            )
        alembic("downgrade", revision_before("WFRUNNER_0001"), environment="dev")
        async with engine.connect() as c:
            assert await scalar(c, _ROLE_ROWS) == 0  # the role is gone
            assert await scalar(c, _PERMISSION_ROWS) == 1  # the permission another role holds stays
    finally:
        async with engine.begin() as c:
            await c.exec_driver_sql(
                "DELETE FROM onboard.auth_group_permission WHERE permission_uid IN "
                "(SELECT uid FROM onboard.auth_permission WHERE code = 'wf_runner.access')"
            )
            await c.exec_driver_sql(
                "DELETE FROM onboard.auth_permission WHERE code = 'wf_runner.access'"
            )
        alembic("upgrade", "head", environment="dev")
