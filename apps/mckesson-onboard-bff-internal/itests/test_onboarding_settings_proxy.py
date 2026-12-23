"""The onboarding settings through the staff API: permission, actor and what reaches the case
service.

The case service is a fake (an httpx mock transport) that records what the API sends. Needs the test
database (see conftest.py), like the other staff tests.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
import pytest_asyncio
from app.main import app
from app.routes.onboarding_settings import get_case_service_client
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.support import ORIGIN

from itests.test_staff_roles import EMAIL, provision
from itests.test_workflow_proxy import _grant, sign_in  # noqa: F401  (a fixture)

TOKEN = "c" * 24
BASE = "/api/onboarding-settings"

# (method, path, needs a body): every route the API offers
ROUTES = [
    ("GET", "", False),
    ("GET", "/current", False),
    ("GET", "/history", False),
    ("GET", "/versions/3", False),
    ("PUT", "", True),
    ("PATCH", "", True),
    ("POST", "/held/2/release", False),
    ("POST", "/held/2/reject", True),
    ("GET", "/rejection-reasons", False),
    ("POST", "/rejection-reasons", True),
    ("PATCH", "/rejection-reasons/hold/awaiting_customer", True),
    ("GET", "/core-data-fields", False),
    ("PATCH", "/core-data-fields/legal_name", True),
    ("GET", "/workflow-versions", False),
]


@pytest_asyncio.fixture
async def case_service(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            202 if request.method in ("PUT", "PATCH") else 200,
            json={"ok": True},
            headers={"content-type": "application/json"},
        )

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    monkeypatch.setenv("CASE_SERVICE_URL", "http://case.test")
    monkeypatch.setenv("CASE_SERVICE_TOKEN", TOKEN)
    app.dependency_overrides[get_case_service_client] = _client
    yield seen
    app.dependency_overrides.pop(get_case_service_client, None)


async def _send(client: AsyncClient, method: str, path: str, body: bool) -> httpx.Response:
    kwargs = {"json": {"x": 1}} if body else {}
    return await client.request(method, BASE + path, headers=ORIGIN, **kwargs)


async def test_every_route_needs_configurator_access_and_nothing_reaches_the_service_without_it(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
) -> None:
    await provision(engine)
    sign_in()
    await _grant(engine, EMAIL, "queue.view_team", "roles.manage")  # other permissions do not do
    for method, path, body in ROUTES:
        assert (await _send(client, method, path, body)).status_code == 403, (method, path)
    assert case_service == []
    await _grant(engine, EMAIL, "configurator.access")
    for method, path, body in ROUTES:
        assert (await _send(client, method, path, body)).status_code in (200, 202), (method, path)
    assert len(case_service) == len(ROUTES)


async def test_a_call_without_a_session_is_refused(
    client: AsyncClient, case_service: list[httpx.Request]
) -> None:
    for method, path, body in ROUTES:
        assert (await _send(client, method, path, body)).status_code == 401, (method, path)
    assert case_service == []


async def test_the_case_service_gets_its_own_key_and_the_signed_in_person_not_the_browsers(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
) -> None:
    uid = await provision(engine)
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()
    r = await client.put(
        BASE,
        params={"base_version_no": "4"},
        json={"required_fields": ["legal_name"]},
        headers={
            **ORIGIN,
            "X-Service-Token": "forged",
            "X-Actor-Uid": "00000000-0000-0000-0000-00000000dead",
            "X-Tenant-Scope": "x",
            "Authorization": "Bearer browser",
        },
    )
    assert r.status_code == 202  # the case service's status and body pass through
    assert r.json() == {"ok": True}
    sent = case_service[0]
    assert (sent.method, sent.url.path) == ("PUT", "/onboarding-settings")
    assert sent.url.params["base_version_no"] == "4"
    assert sent.headers["x-service-token"] == TOKEN
    assert sent.headers["x-actor-uid"] == uid
    assert "authorization" not in sent.headers and "x-tenant-scope" not in sent.headers
    assert "cookie" not in sent.headers
    assert json.loads(sent.content) == {"required_fields": ["legal_name"]}


async def test_the_paths_are_fixed_and_unknown_parameters_are_refused(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()
    for path in (
        "/rejection-reasons/other/x",  # not a scope
        "/rejection-reasons/hold/Bad-Key",
        "/core-data-fields/..%2Fcases",
        "/core-data-fields/UPPER",
        "/versions/abc",
        "/held/x/release",
        "/unknown",
        "/current/extra",
    ):
        r = await client.request(
            "PATCH" if "fields" in path else "GET", BASE + path, headers=ORIGIN
        )
        assert r.status_code in (404, 405, 422), path
    assert (await client.get(BASE + "/history?user_type=internal")).status_code == 422
    assert (await client.get(BASE + "/history?limit=5&offset=0&include=log")).status_code == 200
    assert len(case_service) == 1  # only the last one was valid


async def test_a_state_change_must_come_from_the_web_origin(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()
    r = await client.put(BASE, json={}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert case_service == []


async def test_without_settings_nothing_is_sent_and_a_dead_service_is_a_502(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()
    monkeypatch.delenv("CASE_SERVICE_TOKEN")
    assert (await client.get(BASE)).status_code == 503
    assert case_service == []
    monkeypatch.setenv("CASE_SERVICE_TOKEN", TOKEN)

    async def _dead() -> AsyncIterator[httpx.AsyncClient]:
        def boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down")

        async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as c:
            yield c

    app.dependency_overrides[get_case_service_client] = _dead
    assert (await client.get(BASE)).status_code == 502


async def test_a_refused_service_key_is_a_502_but_a_refused_person_stays_a_403(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],  # noqa: F811
    case_service: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()

    def answering(
        status: int, body: dict[str, object]
    ) -> Callable[[], AsyncIterator[httpx.AsyncClient]]:
        async def _client() -> AsyncIterator[httpx.AsyncClient]:
            def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(status, json=body)

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
                yield c

        return _client

    # the real bodies of the case service: the access-denied handler answers ``detail`` and the
    # ``access_denied`` envelope; only ``detail`` tells the two refusals apart
    envelope = {"error": {"code": "access_denied", "message": "x", "reference": "r"}}
    for status, body, expected in (
        (401, {"detail": "Unauthorized"}, 502),  # the key is wrong or was rotated
        (403, {"detail": "Forbidden", **envelope}, 502),  # the key may not call this route
        (403, {"detail": "actor_not_permitted", **envelope}, 403),  # the person: theirs to see
    ):
        app.dependency_overrides[get_case_service_client] = answering(status, body)
        assert (await client.get(BASE)).status_code == expected, (status, body)
