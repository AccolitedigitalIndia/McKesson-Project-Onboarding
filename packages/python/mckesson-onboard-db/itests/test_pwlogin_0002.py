# ruff: noqa: E501
"""PWLOGIN_0002: the entries create users, tenants, roles and password-less credentials."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import HEAD, alembic, column, revision_before, scalar

_FILE = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "PWLOGIN_0002_users.py"


def _admin_at_head(module: Any) -> list[str]:
    """What portal.admin holds at head after PWLOGIN_0002's grant: that list, and the visibility
    code VIS_0001 maps to a role that already holds something."""
    return sorted([*module.PORTAL_ADMIN_PERMISSIONS, VIEW_ALL_IN_TENANT])


_CLEAR_ADMIN_GRANTS = (
    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
    "(SELECT uid FROM onboard.auth_group WHERE group_name = 'portal.admin')"
)
_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


def _module() -> Any:
    spec = importlib.util.spec_from_file_location("pwlogin_0002_it", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(**change: Any) -> dict[str, Any]:
    entry = {
        "email": "pw-staff@example.com",
        "display_name": "Staff",
        "user_type": "internal",
        "tenant_code": "PS",
        "role": "portal.admin",
        "dob_hash": _HASH,
        "question_1": "q1?",
        "answer_1_hash": _HASH,
        "question_2": "q2?",
        "answer_2_hash": _HASH,
    }
    entry.update(change)
    return entry


async def _provision(engine: AsyncEngine, *users: dict[str, Any]) -> None:
    module = _module()
    async with engine.begin() as c:
        await c.run_sync(lambda sync: module.provision(sync, users))


@pytest.fixture(autouse=True)
async def _at_head(engine: AsyncEngine):  # type: ignore[no-untyped-def]
    alembic("upgrade", "head", environment="dev")
    yield
    async with engine.begin() as c:
        await c.exec_driver_sql("DELETE FROM onboard.user_credential")
        await c.exec_driver_sql("DELETE FROM onboard.\"user\" WHERE email LIKE 'pw-%@example.com'")
        await c.exec_driver_sql("DELETE FROM onboard.tenant WHERE tenant_code = 'PWCUST'")


async def test_a_staff_entry_creates_user_membership_role_and_a_credential_without_password(
    engine: AsyncEngine,
) -> None:
    await _provision(engine, _entry())
    async with engine.connect() as c:
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.\"user\" WHERE email = 'pw-staff@example.com' AND status = 'active'",
            )
            == 1
        )
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.user_tenant ut JOIN onboard.tenant t ON t.uid = ut.tenant_uid JOIN onboard.\"user\" u ON u.uid = ut.user_uid WHERE u.email = 'pw-staff@example.com' AND t.tenant_code = 'PS'",
            )
            == 1
        )
        assert (
            await scalar(
                c,
                "SELECT g.group_name FROM onboard.user_group ug JOIN onboard.auth_group g ON g.uid = ug.group_uid JOIN onboard.\"user\" u ON u.uid = ug.user_uid WHERE u.email = 'pw-staff@example.com'",
            )
            == "portal.admin"
        )
        row = await scalar(
            c,
            "SELECT password_hash IS NULL AND dob_hash LIKE '$argon2id$%' AND question_1 = 'q1?' FROM onboard.user_credential",
        )
        assert row is True


async def test_a_contact_entry_creates_the_customer_tenant_and_a_primary_flag(
    engine: AsyncEngine,
) -> None:
    await _provision(
        engine,
        _entry(
            email="pw-contact@example.com",
            user_type="external",
            role=None,
            tenant_code="PWCUST",
            tenant_name="Customer",
            is_primary=True,
        ),
    )
    async with engine.connect() as c:
        assert (
            await scalar(c, "SELECT tenant_type FROM onboard.tenant WHERE tenant_code = 'PWCUST'")
            == "external"
        )
        assert (
            await scalar(
                c,
                "SELECT is_primary AND okta_user_id IS NULL FROM onboard.user_addon_info a JOIN onboard.\"user\" u ON u.uid = a.user_uid WHERE u.email = 'pw-contact@example.com'",
            )
            is True
        )


async def test_running_it_twice_changes_nothing_and_keeps_a_chosen_password(
    engine: AsyncEngine,
) -> None:
    await _provision(engine, _entry())
    async with engine.begin() as c:
        await c.exec_driver_sql("UPDATE onboard.user_credential SET password_hash = 'chosen'")
    await _provision(engine, _entry())
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.user_credential") == 1
        assert await scalar(c, "SELECT password_hash FROM onboard.user_credential") == "chosen"
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.user_group ug JOIN onboard.\"user\" u ON u.uid = ug.user_uid WHERE u.email = 'pw-staff@example.com'",
            )
            == 1
        )


async def test_an_unknown_role_or_internal_tenant_fails_loudly(engine: AsyncEngine) -> None:
    with pytest.raises(ValueError, match="role"):
        await _provision(engine, _entry(role="no.such.role"))
    with pytest.raises(ValueError, match="internal tenant"):
        await _provision(engine, _entry(tenant_code="NOPE"))


async def test_other_environments_skip_it_and_still_record_the_revision(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
    try:
        alembic("upgrade", "head", environment="prod")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
    finally:
        alembic("downgrade", revision_before("PWLOGIN_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_the_admin_role_gets_its_permissions_in_dev_and_qa_and_only_there(
    engine: AsyncEngine,
) -> None:
    module = _module()
    held = (
        "SELECT p.code FROM onboard.auth_group_permission gp "
        "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
        "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
        "WHERE g.group_name = 'portal.admin' ORDER BY p.code"
    )
    for environment in ("dev", "qa"):
        alembic("downgrade", revision_before("PWLOGIN_0002"), environment=environment)
        async with engine.begin() as c:
            await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)
        alembic("upgrade", "head", environment=environment, seed=True)
        async with engine.connect() as c:
            codes = await column(c, held)
        assert codes == _admin_at_head(module)

    # Any other environment records the revision and grants nothing.
    alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
    async with engine.begin() as c:
        await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)
    alembic("upgrade", "head", environment="prod", seed=True)
    async with engine.connect() as c:
        assert await column(c, held) == []
    alembic("downgrade", revision_before("PWLOGIN_0001"), environment="dev")
    alembic("upgrade", "head", environment="dev")


async def test_upgrading_in_dev_creates_nobody(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
    try:
        alembic("upgrade", "head", environment="dev", seed=True)
        async with engine.connect() as c:
            # PWLOGIN_0004 (the role test users, mckesson_*@mck.com) and ASSIGN_0001 (the PS and SES
            # test users, ps_onb_* and ses_onb_*@mck.com) run after this revision and make their own
            # users: only PWLOGIN_0002's entries are counted here.
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.user_credential c "
                    'JOIN onboard."user" u ON u.uid = c.user_uid '
                    "WHERE u.email NOT LIKE 'mckesson\\_%@mck.com' "
                    "AND u.email NOT LIKE 'ps\\_onb\\_%@mck.com' "
                    "AND u.email NOT LIKE 'ses\\_onb\\_%@mck.com'",
                )
                == 0
            )
    finally:
        async with engine.begin() as c:
            await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)


async def test_an_entry_for_someone_who_exists_adds_nothing(engine: AsyncEngine) -> None:
    async with engine.begin() as c:
        await c.exec_driver_sql(
            'INSERT INTO onboard."user" (user_type, email, display_name, status) '
            "VALUES ('internal', 'pw-staff@example.com', 'Existing', 'active')"
        )
    await _provision(engine, _entry())
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.user_credential") == 0
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.user_group x JOIN onboard.\"user\" u ON u.uid = x.user_uid WHERE u.email = 'pw-staff@example.com'",
            )
            == 0
        )
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.user_tenant x JOIN onboard.\"user\" u ON u.uid = x.user_uid WHERE u.email = 'pw-staff@example.com'",
            )
            == 0
        )


async def test_the_grant_is_idempotent_and_the_downgrade_removes_only_those_mappings(
    engine: AsyncEngine,
) -> None:
    module = _module()
    held = (
        "SELECT p.code FROM onboard.auth_group_permission gp "
        "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
        "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
        "WHERE g.group_name = :g ORDER BY p.code"
    )
    alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
    async with engine.begin() as c:
        await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)
        # A mapping of another role, which the downgrade must not touch.
        await c.exec_driver_sql(
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
            "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
            "WHERE g.group_name = 'primary' AND p.code = 'access.send_invitation' "
            "ON CONFLICT DO NOTHING"
        )
    try:
        alembic("upgrade", "head", environment="dev", seed=True)
        async with engine.begin() as c:
            await c.run_sync(lambda sync: module.grant_portal_admin_permissions(sync))  # 2nd time
        async with engine.connect() as c:
            result = await c.exec_driver_sql(held.replace(":g", "'portal.admin'"))
            assert [r[0] for r in result] == _admin_at_head(module)
        alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
        async with engine.connect() as c:
            admin = await c.exec_driver_sql(held.replace(":g", "'portal.admin'"))
            primary = await c.exec_driver_sql(held.replace(":g", "'primary'"))
            assert [r[0] for r in admin] == []
            assert "access.send_invitation" in [r[0] for r in primary]
    finally:
        async with engine.begin() as c:
            await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)
        alembic("upgrade", "head", environment="dev")


async def test_seed_off_grants_nothing(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("PWLOGIN_0002"), environment="dev")
    async with engine.begin() as c:
        await c.exec_driver_sql(_CLEAR_ADMIN_GRANTS)
    alembic("upgrade", "head", environment="dev", seed=False)  # PWLOGIN_SEED=off
    async with engine.connect() as c:
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
                "ON g.uid = gp.group_uid WHERE g.group_name = 'portal.admin'",
            )
            == 0
        )
