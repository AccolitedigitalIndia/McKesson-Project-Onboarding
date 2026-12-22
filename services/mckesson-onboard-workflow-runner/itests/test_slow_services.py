"""A slow case-service or user-service must not tie up the runner (PR 89 review, item 6).

Intake calls the services while it holds a database connection (and, for a start event, the
opportunity lock). A service that accepts the call and never answers would hold that connection
until the call times out. Two things keep that bounded, and both are tested here against a service
that never answers:

* a call ends at a deadline (``service_timeout_seconds``) and the intake is a 503 with nothing
  kept, so the sender retries;
* only ``intake_concurrency`` events work at once; the rest wait a short time and are
  turned away with a 503, so the pool always has connections left for /ready, the consumer and the
  executor.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.callers import EVENT_SOURCE
from app.config import Settings
from app.main import create_app
from itests.helpers import EVENT_TOKEN, build_client, clean, client, db, post, start_event  # noqa: F401
from itests.test_cut_over_atomicity import stored

TIMEOUT = 0.5  # seconds a call may take in these tests (the default is longer)


@pytest.fixture
async def silent_service() -> AsyncIterator[str]:
    """A service that takes the connection and never answers: the worst slow service."""
    writers: list[asyncio.StreamWriter] = []

    async def hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.append(writer)
        await reader.read()  # until the caller gives up and closes

    server = await asyncio.start_server(hold, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.close()
    for writer in writers:
        writer.close()


@pytest.mark.parametrize("slow", ["case_service_url", "user_service_url"])
async def test_a_service_that_never_answers_ends_intake_in_a_503_at_the_deadline(
    slow: str,
    silent_service: str,
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The deadline is the setting, not the old fixed 10 seconds; nothing is kept; retry works."""
    body = start_event("006-slow-" + slow[:4])
    before = await stored(db)
    async with build_client(
        db,
        caller=EVENT_SOURCE,
        scope=None,
        service_timeout_seconds=TIMEOUT,
        **{slow: silent_service},
    ) as slow_client:
        began = time.monotonic()
        response = await post(slow_client, body)
        took = time.monotonic() - began
    assert response.status_code == 503, response.text
    assert took < 5 * TIMEOUT, f"intake waited {took:.1f}s for a service that never answers"
    assert await stored(db) == before
    retry = await post(client, body)
    assert retry.status_code == 202, retry.text


async def test_slow_start_events_never_use_up_the_pool(
    silent_service: str,
    published: AsyncEngine,
    fresh_workflow_schema: str,
    services: object,
) -> None:
    """Twelve start events meet a service that never answers; the pool has 2 + 5 connections, the
    cap is 2. Without the cap seven events hold a connection each and /ready waits for one."""
    settings = Settings(
        database_url=fresh_workflow_schema,
        pool_size=2,
        service_tokens={EVENT_SOURCE: EVENT_TOKEN},
        case_service_url=silent_service,
        case_service_token="c" * 24,
        user_service_url=silent_service,
        user_service_token="u" * 24,
        service_timeout_seconds=2.0,
        intake_wait_seconds=0.5,
    )
    app = create_app(settings)
    try:
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Service-Token": EVENT_TOKEN},
            ) as http:
                events = [
                    asyncio.create_task(post(http, start_event(f"006-slow-pool-{i}")))
                    for i in range(12)
                ]
                await asyncio.sleep(0.3)  # all twelve are in flight
                began = time.monotonic()
                ready = await http.get("/ready")
                waited = time.monotonic() - began
                results = await asyncio.gather(*events)
    finally:
        await clean(published)
    assert ready.status_code == 200 and waited < 1.0, (ready.status_code, waited)
    assert {r.status_code for r in results} == {503}, [r.status_code for r in results]
    codes = _codes(results)
    assert "runner_busy" in codes, f"nothing was turned away: {codes}"
    assert "service_unavailable" in codes


def _codes(results: list[httpx.Response]) -> set[str]:
    codes: set[str] = set()
    for response in results:
        body: Any = response.json()
        inner = body.get("error", body) if isinstance(body, dict) else {}
        code = inner.get("code") if isinstance(inner, dict) else None
        if isinstance(code, str):
            codes.add(code)
    return codes
