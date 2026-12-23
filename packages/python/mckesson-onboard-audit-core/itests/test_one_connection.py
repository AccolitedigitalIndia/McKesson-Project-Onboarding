"""An audited request needs ONE database connection: the audit row is written on the request's own
session. A second connection, taken while the first is held, would exhaust the pool under load."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from mckesson_db import normalize_url
from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from audit_core import audited, entity_history
from testing.helpers import Caller

pytestmark = pytest.mark.integration


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


# module level, like the route handlers of the services: the decorator resolves handler annotations
# with ``typing.get_type_hints``, which cannot see names local to a function
Session = Annotated[AsyncSession, Depends(get_session)]
STATE = {"n": 0}


async def load(session: AsyncSession) -> dict[str, Any]:
    await session.execute(text("SELECT 1"))  # opens the transaction: the connection is held
    return {"n": STATE["n"]}


def build(factory: async_sessionmaker[AsyncSession], entity_uid: str) -> FastAPI:
    app = FastAPI()
    app.state.session_factory = factory

    @app.middleware("http")
    async def with_caller(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.caller = Caller()
        return await call_next(request)

    @app.post("/bump")
    @audited(
        entity="counter",
        action="update",
        load=load,
        session=get_session,
        entity_uid=lambda ctx: entity_uid,
    )
    async def bump(session: Session) -> dict[str, int]:
        await session.execute(text("SELECT 1"))
        STATE["n"] += 1
        await session.commit()
        return {"n": STATE["n"]}

    return app


async def test_more_concurrent_audited_requests_than_connections_all_succeed(
    database_url: str, engine: AsyncEngine
) -> None:
    # one connection in the pool and no overflow: a request that took a second connection while
    # holding the first would wait for pool_timeout and fail
    pooled = create_async_engine(
        normalize_url(database_url), pool_size=1, max_overflow=0, pool_timeout=5
    )
    entity_uid = uuid.uuid4().hex
    app = build(async_sessionmaker(pooled, expire_on_commit=False), entity_uid)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            responses = await asyncio.gather(*(client.post("/bump") for _ in range(6)))
    finally:
        await pooled.dispose()
    assert [r.status_code for r in responses] == [200] * 6
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        rows = await entity_history(
            session, "counter", entity_uid, scope=TenantScope(True, frozenset())
        )
    assert len(rows) == 6
