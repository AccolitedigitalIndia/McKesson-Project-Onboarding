"""FastAPI dependency that provides one `AsyncSession` per request.

Transaction boundaries are explicit: handlers that write call
`await session.commit()` themselves, before the response is built. The
dependency only guarantees cleanup — it rolls back anything uncommitted
(including after an exception) and closes the session. Committing inside the
dependency's teardown is avoided on purpose: depending on FastAPI's
dependency scope that can run after the response has been sent, so a failed
commit would be reported to the client as success.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        try:
            yield session
        finally:
            if session.in_transaction():
                await session.rollback()


SessionDep = Annotated[AsyncSession, Depends(get_session)]
