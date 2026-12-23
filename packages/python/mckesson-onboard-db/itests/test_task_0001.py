"""TASK_0001: the five department team lead roles exist in every environment with their four
permissions, and ``runtime.task`` gets ``task_type``."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import HEAD, alembic, column, revision_before, scalar

_ROLES = [
    "credit.team_lead",
    "customer_success.team_lead",
    "gpo.team_lead",
    "mdm.team_lead",
    "technology.team_lead",
]
_SPECIALISTS = [r.replace("team_lead", "specialist") for r in _ROLES]
_LEAD_ROLES = (
    "SELECT group_name FROM onboard.auth_group WHERE group_name LIKE '%.team_lead' ORDER BY 1"
)
# ROLE_0005 adds validation.override and case.view_cross_team to credit.team_lead
_ROLE_0005_ROWS = 2
_PERMISSION_ROWS = (
    "SELECT count(*) FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = ANY(ARRAY["
    + ",".join(f"'{r}'" for r in _ROLES)
    + "])"
)
_SPECIALIST_CODES = (
    "SELECT g.group_name, p.code FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
    "WHERE g.group_name LIKE '%.specialist' AND g.group_name = ANY(ARRAY["
    + ",".join(f"'{r}'" for r in _SPECIALISTS)
    + "]) ORDER BY 1, 2"
)
_TASK_TYPE = (
    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
    "AND table_name = 'task' AND column_name = 'task_type'"
)


async def test_dev_and_qa_get_the_roles_with_the_four_permissions(
    engine: AsyncEngine,
) -> None:
    try:
        for environment in ("dev", "qa"):
            alembic("downgrade", revision_before("TASK_0001"), environment=environment)
            alembic("upgrade", "head", environment=environment)
            async with engine.connect() as c:
                roles = await column(c, _LEAD_ROLES)
                assert set(_ROLES) <= set(roles)
                assert await scalar(c, _PERMISSION_ROWS) == 4 * len(_ROLES) + _ROLE_0005_ROWS
                assert await scalar(c, _TASK_TYPE) == 1
                # a specialist can sign in, see what is assigned to them and approve it
                async_rows = (await c.execute(text(_SPECIALIST_CODES))).all()
                assert {(r[0], r[1]) for r in async_rows} == {
                    (s, code)
                    for s in _SPECIALISTS
                    for code in ("queue.view_own", "signoff.business_unit")
                }
    finally:
        alembic("downgrade", revision_before("TASK_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_every_environment_gets_the_same_roles_and_permissions(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("TASK_0001"), environment="dev")
    try:
        alembic("upgrade", "head", environment="prod")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
            assert set(_ROLES) <= set(await column(c, _LEAD_ROLES))
            assert await scalar(c, _PERMISSION_ROWS) == 4 * len(_ROLES) + _ROLE_0005_ROWS
    finally:
        alembic("downgrade", revision_before("TASK_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_the_downgrade_removes_the_roles_and_the_column(engine: AsyncEngine) -> None:
    alembic("upgrade", "head", environment="dev")
    alembic("downgrade", revision_before("TASK_0001"), environment="dev")
    try:
        async with engine.connect() as c:
            assert not set(_ROLES) & set(await column(c, _LEAD_ROLES))
            assert await scalar(c, _TASK_TYPE) == 0
    finally:
        alembic("upgrade", "head", environment="dev")
