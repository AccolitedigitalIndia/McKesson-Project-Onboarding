"""A write is committed before the response goes out, and a failed commit is a 5xx."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from tests.helpers import AsTheRouteCaller, make_settings
from tests.integration.test_create_get import internal


async def test_failed_commit_is_a_500_and_stores_nothing(
    client: httpx.AsyncClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken_commit(self: AsyncSession) -> None:
        raise RuntimeError("commit failed")

    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            monkeypatch.setattr(AsyncSession, "commit", broken_commit)
            response = await c.post("/users", json=internal("lost@mckesson.com"))
            monkeypatch.undo()
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    listing = (await client.get("/users", params={"email": "lost@mckesson.com"})).json()
    assert listing["total"] == 0
