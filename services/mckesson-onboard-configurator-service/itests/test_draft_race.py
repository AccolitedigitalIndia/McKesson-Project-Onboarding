"""Two people asking for the draft of one workflow at the same moment get the same draft.

This one needs real, committed data and two connections (the other integration tests work in one
uncommitted transaction), so it seeds the V2 workflow in a database of its own.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.callers import BFF_INTERNAL, WORKFLOW_RUNNER
from app.config import Settings
from app.db import get_session
from app.identity import use as use_identity
from app.main import create_app
from app.repository import configurator as configurator_repository
from itests.helpers import ALL_PERMISSIONS, BFF_TOKEN, RUNNER_TOKEN, TEST_ACTOR, FixedDirectory
from testing.sql_files import SCRIPTS_DIR, scripts, statements

MIGRATIONS = Path(__file__).resolve().parents[3] / "packages" / "python" / "mckesson-onboard-db"


def _migrate(url: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), "upgrade", "head"],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url},
    )


@pytest_asyncio.fixture
async def committed(database_url: str) -> AsyncIterator[AsyncEngine]:
    """A database of its own (the test database's name + ``_race``), migrated and seeded with
    committed data, dropped at the end (the shared one cannot be downgraded once it holds a draft).
    """
    base = make_url(database_url)
    race_name = f"{base.database}_race"
    admin = create_async_engine(normalize_url(database_url), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{race_name}" WITH (FORCE)')
        await conn.exec_driver_sql(f'CREATE DATABASE "{race_name}"')
    race_url = base.set(database=race_name).render_as_string(hide_password=False)
    engine = create_async_engine(normalize_url(race_url), pool_size=4)
    try:
        _migrate(race_url)
        async with engine.begin() as conn:
            for path in [*scripts(), *sorted((SCRIPTS_DIR / "v2").glob("*.sql"))]:
                for statement in statements(path.read_text(encoding="utf-8")):
                    await conn.exec_driver_sql(statement)
        yield engine
    finally:
        await engine.dispose()
        async with admin.connect() as conn:
            await conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{race_name}" WITH (FORCE)')
        await admin.dispose()


def _client(engine: AsyncEngine, *, system: bool = False) -> httpx.AsyncClient:
    """The staff BFF's call for the test person; ``system``: a call with no person (the dev actor,
    allowed because these tests run with no ENVIRONMENT)."""
    app = create_app(
        Settings(
            database_url="postgresql://unused@localhost/none",
            service_tokens={BFF_INTERNAL: BFF_TOKEN, WORKFLOW_RUNNER: RUNNER_TOKEN},
            allow_dev_actor=system,
        ),
        identity=FixedDirectory(ALL_PERMISSIONS),
    )

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=engine, expire_on_commit=False) as s:
            try:
                yield s
            except BaseException:
                await s.rollback()
                raise

    app.dependency_overrides[get_session] = session
    use_identity(FixedDirectory(ALL_PERMISSIONS))
    headers = {"X-Service-Token": BFF_TOKEN}
    if not system:
        headers["X-Actor-Uid"] = TEST_ACTOR
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    )


async def test_a_draft_that_cannot_get_the_lock_in_time_is_a_409_draft_busy(
    committed: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(configurator_repository, "LOCK_TIMEOUT", "300ms")
    async with committed.connect() as holder:
        transaction = await holder.begin()
        await holder.exec_driver_sql(
            "SELECT uid FROM config.workflow WHERE workflow_key = 'onboarding_v2' FOR UPDATE"
        )
        async with _client(committed) as client:
            busy = await client.post("/configurator/workflows/onboarding_v2/draft")
        await transaction.rollback()
    assert busy.status_code == 409, busy.text
    assert busy.json()["error"]["code"] == "draft_busy"
    async with _client(committed) as client:  # the lock is let go: the same call works
        free = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert free.status_code == 200, free.text
    assert free.json()["created"] is True


async def test_a_call_that_finds_the_draft_lets_go_of_the_lock_at_once(
    committed: AsyncEngine,
) -> None:
    async with _client(committed) as client:
        assert (await client.post("/configurator/workflows/onboarding_v2/draft")).status_code == 200
        again = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert again.status_code == 200 and again.json()["created"] is False
    async with committed.connect() as other:  # no lock is left on the workflow's row
        await other.exec_driver_sql(
            "SELECT uid FROM config.workflow WHERE workflow_key = 'onboarding_v2' FOR UPDATE NOWAIT"
        )


async def test_two_concurrent_requests_for_a_draft_make_one_draft(committed: AsyncEngine) -> None:
    async with _client(committed) as a, _client(committed) as b:
        results = await asyncio.gather(
            a.post("/configurator/workflows/onboarding_v2/draft"),
            b.post("/configurator/workflows/onboarding_v2/draft"),
        )
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    bodies = [r.json() for r in results]
    assert bodies[0]["version_id"] == bodies[1]["version_id"]
    assert sorted(b["created"] for b in bodies) == [False, True]
    async with committed.connect() as conn:
        drafts = (
            await conn.exec_driver_sql(
                "SELECT count(*) FROM config.workflow_version WHERE status = 'draft'"
            )
        ).scalar_one()
    assert drafts == 1


# ------------------------------------------------------------------ two-person rule vs an edit
async def _system_draft(engine: AsyncEngine) -> tuple[str, str]:
    """A draft made by the system user (so the test person is neither its creator nor an editor
    yet), and one of its steps."""
    async with _client(engine, system=True) as system:
        made = await system.post("/configurator/workflows/onboarding_v2/draft")
    assert made.status_code == 200, made.text
    draft = str(made.json()["version_id"])
    async with engine.connect() as conn:
        step = (
            await conn.exec_driver_sql(
                "SELECT uid FROM config.workflow_step "
                f"WHERE workflow_version_uid = '{draft}' LIMIT 1"
            )
        ).scalar_one()
    return draft, str(step)


async def test_an_approval_waits_for_an_edit_in_flight_and_then_sees_it(
    committed: AsyncEngine,
) -> None:
    """The edit holds the version's row (FOR SHARE) and has not committed; the approval (FOR UPDATE)
    must wait for it, and then find the person among the editors: 409, not an approval."""
    draft, step = await _system_draft(committed)
    async with committed.connect() as editor, _client(committed) as client:
        edit = await editor.begin()
        await editor.exec_driver_sql(
            f"SELECT 1 FROM config.workflow_version WHERE uid = '{draft}' FOR SHARE"
        )
        await editor.exec_driver_sql(
            f"UPDATE config.workflow_step SET name = 'Mine', updated_by = '{TEST_ACTOR}' "
            f"WHERE uid = '{step}'"
        )
        approving = asyncio.ensure_future(client.post(f"/configurator/versions/{draft}/approve"))
        await asyncio.sleep(0.5)
        assert not approving.done(), "the approval did not wait for the edit in flight"
        await edit.commit()
        got = await approving
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "approver_is_editor"
    async with committed.connect() as conn:
        status = (
            await conn.exec_driver_sql(
                f"SELECT status FROM config.workflow_version WHERE uid = '{draft}'"
            )
        ).scalar_one()
    assert status == "draft"


async def test_an_edit_waits_for_an_approval_in_flight_and_is_then_refused(
    committed: AsyncEngine,
) -> None:
    draft, step = await _system_draft(committed)
    async with committed.connect() as approver, _client(committed) as client:
        approval = await approver.begin()
        await approver.exec_driver_sql(
            "UPDATE config.workflow_version SET status = 'approved', "
            f"approved_by = '{TEST_ACTOR}', approved_at = now() WHERE uid = '{draft}'"
        )
        editing = asyncio.ensure_future(
            client.patch(f"/configurator/steps/{step}", json={"name": "Too late"})
        )
        await asyncio.sleep(0.5)
        assert not editing.done(), "the edit did not wait for the approval in flight"
        await approval.commit()
        got = await editing
    assert got.status_code == 409, got.text
    assert got.json()["error"]["code"] == "not_a_draft"


async def test_an_edit_and_an_approval_by_one_person_at_once_never_both_succeed(
    committed: AsyncEngine,
) -> None:
    draft, step = await _system_draft(committed)
    async with _client(committed) as a, _client(committed) as b:
        edit, approve = await asyncio.gather(
            a.patch(f"/configurator/steps/{step}", json={"name": "Mine"}),
            b.post(f"/configurator/versions/{draft}/approve"),
        )
    assert (edit.status_code, approve.status_code) != (200, 200), (edit.text, approve.text)
    if edit.status_code == 200:
        assert approve.json()["error"]["code"] == "approver_is_editor"
    else:
        assert approve.status_code == 200 and edit.json()["error"]["code"] == "not_a_draft"


async def test_an_edit_that_cannot_get_the_version_lock_in_time_is_a_409_draft_busy(
    committed: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(configurator_repository, "LOCK_TIMEOUT", "300ms")
    draft, step = await _system_draft(committed)
    async with committed.connect() as holder, _client(committed) as client:
        held = await holder.begin()
        await holder.exec_driver_sql(
            f"SELECT 1 FROM config.workflow_version WHERE uid = '{draft}' FOR UPDATE"
        )
        busy = await client.patch(f"/configurator/steps/{step}", json={"name": "Waiting"})
        await held.rollback()
    assert busy.status_code == 409, busy.text
    assert busy.json()["error"]["code"] == "draft_busy"


async def test_validate_neither_waits_for_an_edit_nor_blocks_one(committed: AsyncEngine) -> None:
    """Validate only reports: a plain read. A lock on the version's row (an edit's FOR SHARE, an
    approval's FOR UPDATE) does not delay it or turn it into a 500, and it holds nothing."""
    draft, step = await _system_draft(committed)
    for mode in ("FOR SHARE", "FOR UPDATE"):
        async with committed.connect() as holder, _client(committed) as client:
            held = await holder.begin()
            await holder.exec_driver_sql(
                f"SELECT 1 FROM config.workflow_version WHERE uid = '{draft}' {mode}"
            )
            got = await asyncio.wait_for(
                client.post(f"/configurator/versions/{draft}/validate"), timeout=3
            )
            await held.rollback()
        assert got.status_code == 200, (mode, got.text)
    async with committed.connect() as other:  # validate left no lock on the version's row
        await other.exec_driver_sql(
            f"SELECT 1 FROM config.workflow_version WHERE uid = '{draft}' FOR UPDATE NOWAIT"
        )


async def test_the_clone_of_a_draft_is_bounded_by_the_lock_timeout_too(
    committed: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock wait is reset to the same bound (not to "forever") after the workflow's row is
    taken: the setting stays in force for the clone's inserts."""
    seen: list[str] = []
    original = configurator_repository.ConfiguratorRepository.clone_version

    async def spy(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(
            (
                await self.session.execute(configurator_repository.text("SHOW lock_timeout"))
            ).scalar_one()
        )
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(configurator_repository.ConfiguratorRepository, "clone_version", spy)
    async with _client(committed) as client:
        made = await client.post("/configurator/workflows/onboarding_v2/draft")
    assert made.status_code == 200, made.text
    assert seen == ["5s"]
