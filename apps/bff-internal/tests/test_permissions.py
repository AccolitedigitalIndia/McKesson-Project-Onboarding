from collections.abc import AsyncIterator

import pytest
from app.db.models import actions, group_actions, groups, metadata, user_actions
from app.main import app
from app.routes.permissions import get_session
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool


@pytest.fixture
async def maker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all)
    m = async_sessionmaker(engine, expire_on_commit=False)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with m() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    yield m
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.fixture
async def client(maker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    async with maker() as s, s.begin():
        g = {}
        for n in ("A", "B", "Empty"):
            g[n] = (
                await s.execute(insert(groups).values(name=n).returning(groups.c.id))
            ).scalar_one()
        a = {}
        for n in ("read", "write", "admin"):
            a[n] = (
                await s.execute(insert(actions).values(name=n).returning(actions.c.id))
            ).scalar_one()
        for grp, act in [("A", "read"), ("A", "write"), ("B", "write"), ("B", "admin")]:
            await s.execute(insert(group_actions).values(group_id=g[grp], action_id=a[act]))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _stored(maker: async_sessionmaker[AsyncSession]) -> set[str]:
    async with maker() as s:
        rows = await s.execute(
            select(actions.c.name).join(user_actions, user_actions.c.action_id == actions.c.id)
        )
        return {r[0] for r in rows}


async def test_no_matching_group_is_403(client: AsyncClient) -> None:
    r = await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["Nope"]})
    assert r.status_code == 403


async def test_group_without_actions_is_403(client: AsyncClient) -> None:
    r = await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["Empty"]})
    assert r.status_code == 403


async def test_unique_actions_across_groups(
    client: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    r = await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["A", "B"]})
    assert r.status_code == 200
    assert r.json()["actions"] == ["admin", "read", "write"]
    assert await _stored(maker) == {"admin", "read", "write"}


async def test_second_call_replaces_previous(
    client: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["A"]})
    r = await client.post("/permissions/sync", json={"email": "U@x.com", "groups": ["B"]})
    assert r.status_code == 200
    assert await _stored(maker) == {"write", "admin"}


async def test_failed_call_keeps_existing_actions(
    client: AsyncClient, maker: async_sessionmaker[AsyncSession]
) -> None:
    await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["A"]})
    await client.post("/permissions/sync", json={"email": "u@x.com", "groups": ["Nope"]})
    assert await _stored(maker) == {"read", "write"}


async def test_staff_user_inactive_requires_deactivated_at(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    from app.db.models import staff_users
    from sqlalchemy.exc import IntegrityError

    base = {"idp_user_id": "i1", "name": "n", "email": "i@x.com"}
    async with maker() as s:
        with pytest.raises(IntegrityError):
            await s.execute(insert(staff_users).values(**base, status="inactive"))
            await s.commit()
