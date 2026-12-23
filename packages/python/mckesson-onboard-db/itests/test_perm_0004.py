"""Migration PERM_0004: the Team Lead holds case.view_all_in_tenant."""

from __future__ import annotations

import importlib.util
from types import ModuleType

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import MODULE_ROOT, alembic, column, scalar

LEAD = "onboarding.team_lead"
CODE = "case.view_all_in_tenant"
_CODES_OF_LEAD = (
    "SELECT p.code FROM onboard.auth_group_permission gp "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
    "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid WHERE g.group_name = :g"
)
_TOTAL = "SELECT count(*) FROM onboard.auth_group_permission"
_FILE = MODULE_ROOT / "migrations" / "versions" / "PERM_0004_team_lead_view_all_in_tenant.py"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("perm_0004_it", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_team_lead_holds_the_view_all_code_with_its_other_codes(
    engine: AsyncEngine,
) -> None:
    alembic("upgrade", "head")
    async with engine.connect() as c:
        held = set(map(str, await column(c, _CODES_OF_LEAD, g=LEAD)))
    assert {CODE, "case.hold", "case.cancel", "queue.view_own", "task.reassign"} <= held


async def test_running_the_upgrade_twice_changes_nothing(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    module = _module()
    async with engine.connect() as c:
        before = await scalar(c, _TOTAL)
    async with engine.begin() as c:
        await c.execute(text(module._INSERT), {"n": module._GROUP, "c": module._CODE})
    async with engine.connect() as c:
        assert await scalar(c, _TOTAL) == before


async def test_downgrading_removes_only_this_mapping(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    try:
        async with engine.connect() as c:
            before = await scalar(c, _TOTAL)
        alembic("downgrade", "PERM_0003")
        async with engine.connect() as c:
            held = set(map(str, await column(c, _CODES_OF_LEAD, g=LEAD)))
            assert CODE not in held and "case.hold" in held and "task.reassign" in held
            assert await scalar(c, _TOTAL) == before - 1
    finally:
        alembic("upgrade", "head")
