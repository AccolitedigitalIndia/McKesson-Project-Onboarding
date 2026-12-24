"""241226_3_CLEANUP_01: seeded test sign-in credentials are retired in dev and qa, others stay.

The seeded values are read from the earlier revision files, never repeated here.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, column, revision_before, scalar

_VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
_REVISION = "241226_3_CLEANUP_01"
_OTHER = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"

_CREDENTIALS = (
    "SELECT u.email FROM onboard.user_credential c "
    'JOIN onboard."user" u ON u.uid = c.user_uid '
    "WHERE u.email LIKE 'pw-%@example.com' ORDER BY u.email"
)
_SESSIONS = (
    "SELECT u.email || ' ' || s.idp_issuer FROM onboard.user_session s "
    'JOIN onboard."user" u ON u.uid = s.user_uid '
    "WHERE u.email LIKE 'pw-%@example.com' ORDER BY 1"
)
_USERS = "SELECT count(*) FROM onboard.\"user\" WHERE email LIKE 'pw-%@example.com'"


def _module(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"{name}_it", _VERSIONS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
async def _before_the_revision(engine: AsyncEngine):  # type: ignore[no-untyped-def]
    alembic("upgrade", "head", environment="dev")
    alembic("downgrade", revision_before(_REVISION), environment="dev")
    try:
        await _seed(engine)
        yield
    finally:
        async with engine.begin() as c:
            await c.exec_driver_sql(
                "DELETE FROM onboard.\"user\" WHERE email LIKE 'pw-%@example.com'"
            )
        alembic("upgrade", "head", environment="dev")


async def _seed(engine: AsyncEngine) -> None:
    """Users made by the earlier revisions' own code, with their committed values, and controls."""
    passwords = _module("PWLOGIN_0004_role_test_users")
    setups = _module("PWLOGIN_0002_users")
    seeded = setups.USERS[0]

    def password_user(email: str) -> tuple[str, str, str, str]:
        return (email, "Test", "onboarding.specialist", "PS")

    def setup_user(email: str, **change: str) -> dict[str, Any]:
        return {**seeded, "email": email, "tenant_code": "PS", **change}

    def run(sync: Any) -> None:
        passwords.provision(sync, [password_user("pw-seeded@example.com")], passwords.PASSWORD_HASH)
        passwords.provision(sync, [password_user("pw-changed@example.com")], _OTHER)
        setups.provision(
            sync,
            [
                setup_user("pw-unclaimed@example.com"),
                setup_user("pw-claimed@example.com"),
                setup_user("pw-own@example.com", answer_1_hash=_OTHER, answer_2_hash=_OTHER),
            ],
        )

    async with engine.begin() as c:
        await c.run_sync(run)
        await c.exec_driver_sql(
            f"UPDATE onboard.user_credential SET password_hash = '{_OTHER}' WHERE user_uid = "
            "(SELECT uid FROM onboard.\"user\" WHERE email = 'pw-claimed@example.com')"
        )
        for n, (email, issuer) in enumerate(
            (
                ("pw-seeded@example.com", "password-login"),
                ("pw-seeded@example.com", "https://idp.example.test"),
                ("pw-changed@example.com", "password-login"),
            )
        ):
            await c.exec_driver_sql(
                "INSERT INTO onboard.user_session (user_uid, token_hash, idp_issuer, expires_at) "
                f"SELECT uid, decode('c{n}', 'hex'), '{issuer}', now() + interval '1 hour' "
                f"FROM onboard.\"user\" WHERE email = '{email}'"
            )


@pytest.mark.parametrize("environment", ["dev", "qa"])
async def test_seeded_credentials_go_and_the_others_stay(
    engine: AsyncEngine, environment: str
) -> None:
    alembic("upgrade", _REVISION, environment=environment)
    async with engine.connect() as c:
        assert await column(c, _CREDENTIALS) == [
            "pw-changed@example.com",
            "pw-claimed@example.com",
            "pw-own@example.com",
        ]
        assert await scalar(c, _USERS) == 5
        assert await column(c, _SESSIONS) == [
            "pw-changed@example.com password-login",
            "pw-seeded@example.com https://idp.example.test",
        ]
        # The chosen password stays; the seeded set-up values are gone from that row only.
        assert await column(
            c,
            "SELECT u.email FROM onboard.user_credential c "
            'JOIN onboard."user" u ON u.uid = c.user_uid '
            "WHERE u.email LIKE 'pw-%@example.com' AND c.answer_1_hash IS NOT NULL",
        ) == ["pw-own@example.com"]


@pytest.mark.parametrize("environment", ["local", "prod", None])
async def test_other_environments_keep_everything(
    engine: AsyncEngine, environment: str | None
) -> None:
    alembic("upgrade", _REVISION, environment=environment)
    async with engine.connect() as c:
        assert len(await column(c, _CREDENTIALS)) == 5


async def test_the_downgrade_restores_nothing(engine: AsyncEngine) -> None:
    alembic("upgrade", _REVISION, environment="dev")
    alembic("downgrade", revision_before(_REVISION), environment="dev")
    async with engine.connect() as c:
        assert len(await column(c, _CREDENTIALS)) == 3
