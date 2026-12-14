"""The per-client request limit on the open password routes, and the bounded wait for a check slot."""

from __future__ import annotations

from weakref import WeakKeyDictionary

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from session_login import password_login, rate_limit
from session_login.password_login import CheckBusy, check_slot


def test_calls_over_the_limit_wait_until_the_window_has_passed() -> None:
    for i in range(rate_limit.LIMITS["login"]):
        assert rate_limit.allow("login", "1.2.3.4", now=100.0 + i) is None
    wait = rate_limit.allow("login", "1.2.3.4", now=110.0)
    assert wait is not None and 1 <= wait <= rate_limit.WINDOW_SECONDS
    assert rate_limit.allow("login", "1.2.3.4", now=100.0 + rate_limit.WINDOW_SECONDS) is None


def test_clients_and_routes_are_counted_apart() -> None:
    for _ in range(rate_limit.LIMITS["login"]):
        assert rate_limit.allow("login", "1.2.3.4", now=1.0) is None
    assert rate_limit.allow("login", "1.2.3.4", now=1.0) is not None
    assert rate_limit.allow("login", "5.6.7.8", now=1.0) is None
    assert rate_limit.allow("status", "1.2.3.4", now=1.0) is None


def test_the_table_stays_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "MAX_CLIENTS", 3)
    for i in range(10):
        rate_limit.allow("status", f"10.0.0.{i}", now=1.0)
    assert len(rate_limit._hits) <= 3  # noqa: SLF001


def _app() -> FastAPI:
    app = FastAPI()

    @app.post("/x", dependencies=[Depends(rate_limit.limit("login"))])
    async def x() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_the_dependency_answers_429_with_retry_after_and_keys_on_the_proxy_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRUSTED_PROXY_COUNT", raising=False)
    client = TestClient(_app())
    # The client's own (spoofable) entries on the left do not give it a new bucket.
    for i in range(rate_limit.LIMITS["login"]):
        r = client.post("/x", headers={"x-forwarded-for": f"9.9.9.{i}, 7.7.7.7"})
        assert r.status_code == 200
    r = client.post("/x", headers={"x-forwarded-for": "1.1.1.1, 7.7.7.7"})
    assert r.status_code == 429
    assert r.json()["detail"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    assert client.post("/x", headers={"x-forwarded-for": "1.1.1.1, 8.8.8.8"}).status_code == 200


@pytest.mark.asyncio
async def test_a_request_gives_up_when_no_check_slot_frees(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(password_login, "MAX_CONCURRENT_CHECKS", 1)
    # A cache of its own for this test: the tests share one event loop, so a 1-slot semaphore left in the shared
    # cache would limit every later test (monkeypatch puts the shared one back).
    monkeypatch.setattr(password_login, "_slots", WeakKeyDictionary())
    monkeypatch.setattr(password_login, "SLOT_WAIT_SECONDS", 0.05)
    async with check_slot():
        with pytest.raises(CheckBusy):
            async with check_slot():
                pass
    async with check_slot():  # released again afterwards
        pass
