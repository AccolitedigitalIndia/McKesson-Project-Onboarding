"""Migration PWLOGIN_0001: the password table exists in dev and qa and nowhere else."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import HEAD, alembic, revision_before, scalar

_EXISTS = "SELECT to_regclass('onboard.user_credential') IS NOT NULL"


async def test_local_dev_and_qa_get_the_table(engine: AsyncEngine) -> None:
    for environment in ("local", "dev", "qa"):
        alembic("downgrade", revision_before("PWLOGIN_0001"), environment=environment)
        async with engine.connect() as c:
            assert await scalar(c, _EXISTS) is False
        alembic("upgrade", "head", environment=environment)
        async with engine.connect() as c:
            assert await scalar(c, _EXISTS) is True
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD


@pytest.mark.parametrize("environment", ["prod", "stage", None])
async def test_every_other_environment_records_the_revision_and_creates_nothing(
    engine: AsyncEngine, environment: str | None
) -> None:
    alembic("downgrade", revision_before("PWLOGIN_0001"), environment="dev")
    try:
        alembic("upgrade", "head", environment=environment)
        async with engine.connect() as c:
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
            assert await scalar(c, _EXISTS) is False
    finally:
        # Leave the shared test database as the other tests expect it: at head, with the table.
        alembic("downgrade", revision_before("PWLOGIN_0001"), environment="dev")
        alembic("upgrade", "head", environment="dev")


async def test_a_password_row_goes_with_its_user(engine: AsyncEngine) -> None:
    alembic("upgrade", "head", environment="dev")
    async with engine.begin() as c:
        uid = await scalar(
            c,
            'INSERT INTO onboard."user" (user_type, email, display_name, status) '
            "VALUES ('internal', 'pw-test@example.com', 'PW', 'active') RETURNING uid",
        )
        await c.execute(
            text("INSERT INTO onboard.user_credential (user_uid, password_hash) VALUES (:u, 'x')"),
            {"u": uid},
        )
        await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
        assert await scalar(c, "SELECT count(*) FROM onboard.user_credential") == 0
