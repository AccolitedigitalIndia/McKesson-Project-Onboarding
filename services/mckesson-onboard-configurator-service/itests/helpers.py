"""Fixtures shared by the integration tests: a published V2 workflow, a client over it.

Each test works in a savepoint that is rolled back, inside one transaction per module that is never
committed (a published version cannot be changed, so the module starts from empty schemas).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    create_async_engine,
)

from app.callers import BFF_INTERNAL, WORKFLOW_RUNNER
from app.config import Settings
from app.db import get_session
from app.identity import use as use_identity
from app.main import create_app
from app.permissions import CONFIGURATOR
from testing.sql_files import SCRIPTS_DIR, scripts, statements

BFF_TOKEN = "test-bff-internal-key-0123456789"
RUNNER_TOKEN = "test-workflow-runner-key-0123456789"
TEST_ACTOR = "00000000-0000-0000-0002-000000000001"  # the seeded dev user
ALL_PERMISSIONS = frozenset(CONFIGURATOR)


@pytest_asyncio.fixture(scope="module")
async def published(fresh_workflow_schema: str) -> AsyncIterator[AsyncConnection]:
    """The V2 workflow, seeded and published, in a transaction that is never committed."""
    engine = create_async_engine(normalize_url(fresh_workflow_schema))
    async with engine.connect() as conn:
        outer = await conn.begin()
        for path in [*scripts(), *sorted((SCRIPTS_DIR / "v2").glob("*.sql"))]:
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
        yield conn
        await outer.rollback()
    await engine.dispose()


@pytest_asyncio.fixture
async def db(published: AsyncConnection) -> AsyncIterator[AsyncConnection]:
    savepoint = await published.begin_nested()
    yield published
    if savepoint.is_active:
        await savepoint.rollback()


class FixedDirectory:
    """The user-service's stand-in: the permissions the test person holds."""

    def __init__(
        self, granted: frozenset[str] = ALL_PERMISSIONS, person: str | None = TEST_ACTOR
    ) -> None:
        self.granted, self.person = granted, person

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        return self.granted if str(user_uid) == self.person else frozenset()


def build_client(
    db: AsyncConnection,
    *,
    caller: str = BFF_INTERNAL,
    granted: frozenset[str] = ALL_PERMISSIONS,
    actor: str | None = TEST_ACTOR,
    **settings: Any,
) -> httpx.AsyncClient:
    """A client of the app over ``db``; it sends the key of ``caller`` (and the BFF's actor).

    ``actor`` is the person the BFF names; None names nobody. The directory is process-wide, so
    with two clients open at once the last one built decides who is permitted."""
    app = create_app(
        Settings(
            database_url="postgresql://unused@localhost/none",
            service_tokens={BFF_INTERNAL: BFF_TOKEN, WORKFLOW_RUNNER: RUNNER_TOKEN},
            **settings,
        ),
        identity=FixedDirectory(granted, actor),
    )

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as s:
            try:
                yield s
            except BaseException:
                await s.rollback()
                raise

    app.dependency_overrides[get_session] = session
    # The transport runs no lifespan, which would set it.
    use_identity(FixedDirectory(granted, actor))
    headers = {"X-Service-Token": BFF_TOKEN if caller == BFF_INTERNAL else RUNNER_TOKEN}
    if caller == BFF_INTERNAL and actor is not None:
        headers["X-Actor-Uid"] = actor
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    )


@pytest_asyncio.fixture
async def client(db: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    """The staff BFF calling the Configurator, for a person who holds ``configurator.access``."""
    async with build_client(db) as c:
        yield c


@pytest_asyncio.fixture
async def runner(db: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    """The workflow runner calling the read API."""
    async with build_client(db, caller=WORKFLOW_RUNNER) as c:
        yield c


async def one(db: AsyncConnection, sql: str) -> Any:
    return (await db.exec_driver_sql(sql)).scalar_one()


async def rows(db: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in (await db.exec_driver_sql(sql)).all()]
