"""Only the workflow runner may call the case routes."""

from __future__ import annotations

import uuid

import httpx

from app.main import create_app
from testing.helpers import make_settings

ROUTES = [
    ("POST", "/cases"),
    ("GET", "/cases/by-opportunity/006X"),
    ("GET", f"/cases/{uuid.uuid4()}"),
    ("PUT", f"/cases/{uuid.uuid4()}/primary-user"),
    ("PUT", f"/cases/{uuid.uuid4()}/owner"),
    ("PUT", f"/cases/{uuid.uuid4()}/accounts"),
    ("PUT", f"/cases/{uuid.uuid4()}/start-values"),
    ("PUT", f"/cases/{uuid.uuid4()}/identifiers"),
    ("PUT", f"/cases/{uuid.uuid4()}/external-refs"),
    ("POST", f"/cases/{uuid.uuid4()}/workflow/init"),
    ("POST", f"/cases/{uuid.uuid4()}/workflow/start"),
    ("POST", f"/cases/{uuid.uuid4()}/records/validate"),
]


async def test_no_key_or_a_wrong_key_is_401_on_every_route(seeded_database: str) -> None:
    app = create_app(make_settings(seeded_database))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            for method, path in ROUTES:
                assert (await c.request(method, path)).status_code == 401, path
                wrong = await c.request(method, path, headers={"x-service-token": "w" * 30})
                assert wrong.status_code == 401, path
