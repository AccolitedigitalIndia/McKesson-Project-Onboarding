"""The saved dashboard role on real database sessions (needs the test database).

The unit tests keep the choice in memory (no session row). Here a person signs in through the
database session backend, so ``caller.session_uid`` names a real ``onboard.user_session`` row and
the choice is written to and read from that row.
"""

from __future__ import annotations

from fastapi import FastAPI
from session_login.backend import SessionCoreBackend
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.db_fixtures import (
    EMAIL,
    FakeOkta,
    _user,
    add_role,
    client_for,
    load_matrix,
    remove_role,
    sign_in_staff,
)

LEAD = "onboarding.team_lead"
SPECIALIST = "onboarding.specialist"
CHOICE = "SELECT view_role FROM onboard.user_session ORDER BY created_at"


async def _staff_with_two_roles(engine: AsyncEngine) -> str:
    await load_matrix(engine)
    uid = await _user(email=EMAIL, role=LEAD)
    await add_role(engine, uid, SPECIALIST)
    return uid


async def _saved(engine: AsyncEngine) -> list[str | None]:
    async with engine.connect() as conn:
        return [row[0] for row in await conn.execute(text(CHOICE))]


async def test_the_choice_is_written_to_the_session_row_and_read_back(
    engine: AsyncEngine, db_app: FastAPI, staff_backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _staff_with_two_roles(engine)
    cookie = await sign_in_staff(staff_backend, okta)
    async with client_for(db_app, cookie) as client:
        # No choice yet: the highest-priority role.
        assert (await client.get("/api/access")).json()["current_role"] == LEAD
        assert await _saved(engine) == [None]

        saved = await client.put("/api/me/view", json={"role": SPECIALIST})
        assert (saved.status_code, saved.json()) == (200, {"role": SPECIALIST})
        # The UPDATE reached the row and was committed, and the next request reads it back.
        assert await _saved(engine) == [SPECIALIST]
        assert (await client.get("/api/access")).json()["current_role"] == SPECIALIST

        await client.put("/api/me/view", json={"role": LEAD})
        assert await _saved(engine) == [LEAD]


async def test_the_choice_belongs_to_one_session_only(
    engine: AsyncEngine, db_app: FastAPI, staff_backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    await _staff_with_two_roles(engine)
    first = await sign_in_staff(staff_backend, okta)
    second = await sign_in_staff(staff_backend, okta)
    async with client_for(db_app, second) as other:
        await other.put("/api/me/view", json={"role": SPECIALIST})
    # A new sign-in ends the older session of the same user; whichever row remains, a fresh
    # sign-in starts with no choice.
    third = await sign_in_staff(staff_backend, okta)
    assert third not in (first, second)
    async with client_for(db_app, third) as fresh:
        assert (await fresh.get("/api/access")).json()["current_role"] == LEAD


async def test_a_saved_role_the_person_no_longer_holds_is_ignored(
    engine: AsyncEngine, db_app: FastAPI, staff_backend: SessionCoreBackend, okta: FakeOkta
) -> None:
    uid = await _staff_with_two_roles(engine)
    cookie = await sign_in_staff(staff_backend, okta)
    async with client_for(db_app, cookie) as client:
        await client.put("/api/me/view", json={"role": SPECIALIST})
        assert (await client.get("/api/access")).json()["current_role"] == SPECIALIST
        await remove_role(engine, uid, SPECIALIST)
        # The row still says specialist, but it is only a selector among roles held now.
        assert await _saved(engine) == [SPECIALIST]
        assert (await client.get("/api/access")).json()["current_role"] == LEAD
        refused = await client.put("/api/me/view", json={"role": SPECIALIST})
        assert (refused.status_code, refused.json()["detail"]) == (403, "role_not_permitted")
