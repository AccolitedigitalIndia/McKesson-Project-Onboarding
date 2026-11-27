"""The permission matrix against a real PostgreSQL: roles in the database become permissions, and
the route guard enforces them on every call (Epic E5, MPL-351).

Skipped unless TEST_DATABASE_URL is set (see test_db_backend.py, whose database fixtures it reuses).
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from app import authz
from app.auth import AuthContext
from app.authz import DbPermissionSource, RouteAuthorization, requires
from app.db.engine import get_engine
from fastapi import Depends, FastAPI
from mckesson_db.permission_matrix import ACTIONS, ROLES
from sqlalchemy import text

from tests.integration.test_db_backend import (  # noqa: F401  (fixtures used by this module)
    _user,
    db,
    migrated,
    pytestmark,
)


async def _load_matrix() -> None:
    """The matrix migration 0010 seeds, loaded from its readable source (other tests in this
    database wipe the roles, so this test brings its own)."""
    async with get_engine().begin() as conn:
        for statement in (
            "DELETE FROM onboard.auth_group_permission",
            "DELETE FROM onboard.auth_group",
            "DELETE FROM onboard.auth_permission",
        ):
            await conn.execute(text(statement))
        for code, description in ACTIONS.items():
            await conn.execute(
                text("INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d)"),
                {"c": code, "d": description},
            )
        for role, codes in ROLES.items():
            await conn.execute(
                text("INSERT INTO onboard.auth_group (group_name) VALUES (:g)"), {"g": role}
            )
            for code in codes:
                await conn.execute(
                    text(
                        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                        "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                        "WHERE g.group_name = :g AND p.code = :c"
                    ),
                    {"g": role, "c": code},
                )


def _auth(user_uid: str, internal: bool) -> AuthContext:
    return AuthContext(
        user_id="sub",
        org_id="",
        email="",
        groups=[],
        user_uid=uuid.UUID(user_uid),
        is_internal=internal,
    )


@pytest.mark.asyncio
async def test_a_staff_role_gives_exactly_the_matrixs_permissions(db: None) -> None:  # noqa: F811
    await _load_matrix()
    uid = await _user(email="lead@mck.test", role="onboarding.team_lead")
    codes = await DbPermissionSource().codes_for(_auth(uid, internal=True))
    assert codes == ROLES["onboarding.team_lead"]


@pytest.mark.asyncio
async def test_a_staff_member_with_no_role_has_no_permission(db: None) -> None:  # noqa: F811
    await _load_matrix()
    uid = await _user(email="norole@mck.test", role=None)
    assert await DbPermissionSource().codes_for(_auth(uid, internal=True)) == frozenset()


@pytest.mark.asyncio
@pytest.mark.parametrize("primary", [True, False])
async def test_a_customer_gets_the_wizard_whatever_their_role_in_the_customer(
    db: None,  # noqa: F811
    primary: bool,
) -> None:
    await _load_matrix()
    uid = await _user(email=f"c{primary}@clinic.test", user_type="external", primary=primary)
    codes = await DbPermissionSource().codes_for(_auth(uid, internal=False))
    assert codes == frozenset({"wizard.access"})


@pytest.mark.asyncio
async def test_a_caller_with_no_user_row_gets_none(db: None) -> None:  # noqa: F811
    bare = AuthContext(user_id="sub", org_id="", email="", groups=[])
    assert await DbPermissionSource().codes_for(bare) is None


@pytest.mark.asyncio
async def test_a_removed_role_stops_working_on_the_next_call(db: None) -> None:  # noqa: F811
    await _load_matrix()
    uid = await _user(email="gone@mck.test", role="credit.specialist")
    source = DbPermissionSource()
    assert "signoff.business_unit" in (await source.codes_for(_auth(uid, internal=True)) or set())
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM onboard.user_group WHERE user_uid = :u"), {"u": uid})
    assert await source.codes_for(_auth(uid, internal=True)) == frozenset()


@pytest.mark.asyncio
async def test_the_guard_enforces_database_permissions(
    db: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard end to end on real rows: a team lead reaches a route a customer does not."""
    await _load_matrix()
    lead = await _user(email="tl@mck.test", role="onboarding.team_lead")
    customer = await _user(email="cu@clinic.test", user_type="external")
    current: dict[str, AuthContext] = {}

    async def who(_request: object) -> AuthContext:
        return current["auth"]

    monkeypatch.setattr(authz, "resolve_auth_context", who)

    app = FastAPI()
    app.router.dependencies.append(Depends(RouteAuthorization(enforce_permissions=lambda: True)))

    @app.get("/cases")
    @requires("case.view_cross_team")
    async def cases() -> dict[str, str]:
        return {"ok": "cases"}

    @app.get("/wizard")
    @requires("wizard.access")
    async def wizard() -> dict[str, str]:
        return {"ok": "wizard"}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        current["auth"] = _auth(lead, internal=True)
        assert (await client.get("/cases")).status_code == 200
        assert (await client.get("/wizard")).status_code == 403
        current["auth"] = _auth(customer, internal=False)
        assert (await client.get("/cases")).status_code == 403
        assert (await client.get("/wizard")).status_code == 200
