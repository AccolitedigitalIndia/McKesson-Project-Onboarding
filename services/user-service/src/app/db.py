"""Engine lifecycle and the per-request session."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Request
from mckesson_db import create_db_engine, create_session_factory
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings


def build_engine(settings: Settings) -> AsyncEngine:
    return create_db_engine(
        settings.database_url,
        application_name="user-service",
        pool_size=settings.pool_size,
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One transaction per request: commit on success, roll back on any exception."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
