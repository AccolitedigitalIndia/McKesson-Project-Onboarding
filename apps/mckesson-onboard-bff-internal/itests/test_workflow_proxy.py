"""The workflow runner through the staff BFF: permission, tenant scope, actor and path guards.

The worker is a fake (an httpx mock transport) that records what the BFF sends. Needs the test
database (see conftest.py), like the other staff tests.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import pytest
import pytest_asyncio
from app.main import app
from app.routes.workflow import get_worker_client
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.support import COOKIE, ORIGIN, memory_session, settings

from itests.test_staff_roles import EMAIL, INTERNAL_TENANT, PS_TENANT, _assign, provision

TASK = "44444444-4444-4444-4444-444444444444"
TOKEN = "w" * 24
CONFIG_TOKEN = "c" * 24


@pytest.fixture
def sign_in(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    state = app.state.session_login
    monkeypatch.setattr(state, "settings", settings())

    def _sign_in(email: str = EMAIL) -> None:
        client.cookies.set(COOKIE, memory_session(state.store, email))

    yield _sign_in


@pytest_asyncio.fixture
async def worker(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[], headers={"content-type": "application/json"})

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://worker.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", TOKEN)
    monkeypatch.setenv("CONFIGURATOR_SERVICE_URL", "http://configurator.test")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKEN", CONFIG_TOKEN)
    app.dependency_overrides[get_worker_client] = _client
    yield seen
    app.dependency_overrides.pop(get_worker_client, None)


async def _grant(
    engine: AsyncEngine, email: str, *codes: str, tenant: str = INTERNAL_TENANT
) -> None:
    """A role holding exactly these permissions, given to the person."""
    group = "wf-" + "-".join(codes)
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO onboard.auth_group (group_name, role_type) "
                "VALUES (:g, 'internal') ON CONFLICT DO NOTHING"
            ),
            {"g": group},
        )
        for code in codes:
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_permission (code) VALUES (:c) ON CONFLICT DO NOTHING"
                ),
                {"c": code},
            )
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :g AND p.code = :c ON CONFLICT DO NOTHING"
                ),
                {"g": group, "c": code},
            )
    await _assign(engine, email, group, tenant)


async def test_the_task_list_needs_a_queue_permission(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    sign_in()
    assert (await client.get("/workflow/tasks")).status_code == 403
    await _grant(engine, EMAIL, "queue.view_own")
    assert (await client.get("/workflow/tasks")).status_code == 200
    assert len(worker) == 1  # the refused call never reached the worker


async def test_the_worker_gets_the_persons_tenants_not_the_browsers(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    uid = await provision(engine)
    await _grant(engine, EMAIL, "queue.view_own")
    sign_in()
    r = await client.get(
        "/workflow/tasks",
        params={"status": "done"},
        headers={
            "X-Tenant-Scope": PS_TENANT,
            "X-Service-Token": "forged",
            "X-Actor-Uid": "00000000-0000-0000-0000-00000000dead",
        },
    )
    assert r.status_code == 200
    sent = worker[0]
    assert sent.headers["x-tenant-scope"] == INTERNAL_TENANT  # read from the database
    assert sent.headers["x-service-token"] == TOKEN
    assert sent.headers["x-actor-uid"] == uid  # the signed-in person, never the browser's word
    assert sent.url.params["status"] == "done"


async def test_a_person_in_two_internal_tenants_sends_both(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) "
                'SELECT u.uid, :t FROM onboard."user" u WHERE lower(u.email) = lower(:e)'
            ),
            {"t": PS_TENANT, "e": EMAIL},
        )
    await _grant(engine, EMAIL, "queue.view_own")
    sign_in()
    assert (await client.get("/workflow/tasks")).status_code == 200
    assert set(worker[0].headers["x-tenant-scope"].split(",")) == {INTERNAL_TENANT, PS_TENANT}


async def test_handoff_readiness_is_read_for_the_persons_tenants(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "queue.view_own")
    sign_in()
    assert (await client.get(f"/workflow/onboardings/{TASK}/milestones")).status_code == 200
    assert worker[0].url.path == f"/onboardings/{TASK}/milestones"
    assert worker[0].headers["x-tenant-scope"] == INTERNAL_TENANT


async def test_an_unknown_query_parameter_is_refused(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "queue.view_own")
    sign_in()
    assert (await client.get("/workflow/tasks?limit=5")).status_code == 422
    assert worker == []


async def test_an_approval_is_made_in_the_name_of_the_signed_in_person(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    uid = await provision(engine)
    sign_in()
    url = f"/workflow/tasks/{TASK}/approve"
    assert (await client.post(url, json={"actor": "x"}, headers=ORIGIN)).status_code == 403
    await _grant(engine, EMAIL, "document.review")
    r = await client.post(url, json={"actor": "someone else", "note": "ok"}, headers=ORIGIN)
    assert r.status_code == 200
    body = json.loads(worker[0].content)
    assert body == {"actor": uid, "note": "ok"}
    assert worker[0].headers["x-actor-uid"] == uid
    assert worker[0].headers["x-tenant-scope"] == INTERNAL_TENANT


async def test_a_bad_approval_body_never_reaches_the_worker(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "document.review")
    sign_in()
    url = f"/workflow/tasks/{TASK}/approve"
    assert (await client.post(url, content=b"[1]", headers=ORIGIN)).status_code == 422
    assert (await client.post(url, content=b"{", headers=ORIGIN)).status_code == 422
    assert (
        await client.post("/workflow/tasks/not-a-uuid/approve", json={}, headers=ORIGIN)
    ).status_code == 422
    assert worker == []


async def test_the_outbox_retry_needs_its_permission(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "document.review")  # may approve, may not retry
    sign_in()
    url = f"/workflow/outbox/{TASK}/retry"
    assert (await client.post(url, headers=ORIGIN)).status_code == 403
    await _grant(engine, EMAIL, "task.reassign")
    assert (await client.post(url, headers=ORIGIN)).status_code == 200
    assert worker[0].url.path == f"/outbox/{TASK}/retry"


async def test_assign_and_the_case_view_routes_need_their_permissions(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "queue.view_own")  # may read, may not assign or edit views
    sign_in()
    assert (await client.get(f"/workflow/cases/{TASK}/view")).status_code == 200
    assert worker[-1].url.path == f"/cases/{TASK}/view"
    body = {"assigned_user_uid": TASK}
    assign = f"/workflow/tasks/{TASK}/assign"
    assert (await client.post(assign, json=body, headers=ORIGIN)).status_code == 403
    assert (await client.get("/workflow/case-views")).status_code == 403
    await _grant(engine, EMAIL, "task.reassign", "roles.manage")
    assert (await client.post(assign, json=body, headers=ORIGIN)).status_code == 200
    assert worker[-1].url.path == f"/tasks/{TASK}/assign"
    assert json.loads(worker[-1].content) == body
    assert (await client.get("/workflow/case-views/credit")).status_code == 200
    draft = "/workflow/case-views/credit/draft"
    put = await client.put(draft, json={"name": "x"}, headers=ORIGIN)
    assert put.status_code == 200 and worker[-1].url.path == "/case-views/credit/draft"
    assert worker[-1].url.host == "configurator.test"  # the templates are the configurator's
    publish = await client.post("/workflow/case-views/credit/publish", headers=ORIGIN)
    assert publish.status_code == 200
    assert (await client.get("/workflow/case-views/a.b")).status_code == 404


async def test_the_configurator_needs_its_permission_and_stays_on_its_own_routes(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "queue.view_team")
    sign_in()
    assert (await client.get("/workflow/configurator/workflows")).status_code == 403
    await _grant(engine, EMAIL, "configurator.access")
    assert (await client.get("/workflow/configurator/workflows")).status_code == 200
    assert worker[-1].url.path == "/configurator/workflows"
    # the definition is the configurator-service's: its own address and key, the person as actor,
    # and no tenant scope (the definition is shared)
    assert worker[-1].url.host == "configurator.test"
    assert worker[-1].headers["x-service-token"] == CONFIG_TOKEN
    assert "x-tenant-scope" not in worker[-1].headers
    assert worker[-1].headers["x-actor-uid"]
    before = len(worker)
    for path in (
        "/workflow/configurator/%2e%2e/tasks",
        "/workflow/configurator/versions/x%3Fa=1",
        "/workflow/configurator//steps",
    ):
        assert (await client.get(path)).status_code == 404, path
    assert len(worker) == before


async def test_without_worker_settings_nothing_is_sent(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "queue.view_own")
    sign_in()
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN")
    assert (await client.get("/workflow/tasks")).status_code == 503
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", TOKEN)
    monkeypatch.delenv("WORKFLOW_RUNNER_URL")
    assert (await client.get("/workflow/tasks")).status_code == 503
    assert worker == []


# --- the runner proxy --------------------------------------------------------------------------


def test_the_runner_proxy_exists_only_when_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import create_app
    from authz_core.audit import _entries

    def paths() -> set[str]:
        return {e.path for e in _entries(create_app().routes)}

    monkeypatch.delenv("WF_RUNNER_UI", raising=False)
    assert "/wfr/{path:path}" not in paths()
    monkeypatch.setenv("WF_RUNNER_UI", "true")
    found = paths()  # create_app refuses to start if a route here declared nothing
    assert "/wfr/{path:path}" in found


@pytest.fixture
def runner_routes() -> Iterator[None]:
    from app.routes import wf_runner

    app.include_router(wf_runner.router)
    yield


async def test_a_person_with_the_wf_runner_permission_reaches_the_runner_but_not_the_admin_routes(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
    runner_routes: None,
) -> None:
    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        def handler(request: httpx.Request) -> httpx.Response:
            worker.append(request)
            return httpx.Response(
                200,
                text="<html><head></head><body>runner</body></html>",
                headers={"content-type": "text/html"},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    app.dependency_overrides[get_worker_client] = _client
    await provision(engine)
    sign_in()
    await _grant(engine, EMAIL, "queue.view_own")
    assert (
        await client.get("/wfr/tasks")
    ).status_code == 403  # some other permission is not enough
    await _grant(engine, EMAIL, "wf_runner.access")
    assert (await client.get("/wfr/tasks")).status_code == 200
    assert (await client.get("/api/admin/access/roles")).status_code == 403  # not an administrator


async def test_the_runner_api_reaches_only_the_routes_the_console_uses(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
    runner_routes: None,
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "roles.manage")
    sign_in()
    ok = await client.get(
        "/wfr/tasks?status=open",
        headers={"X-Tenant-Scope": PS_TENANT, "X-Service-Token": "forged"},
    )
    assert ok.status_code == 200
    assert worker[0].url.path == "/tasks" and worker[0].url.params["status"] == "open"
    assert worker[0].headers["x-tenant-scope"] == INTERNAL_TENANT
    assert worker[0].headers["x-service-token"] == TOKEN
    # the console also reads the handoff milestones of a case and the people who hold a role
    for path in (
        "/wfr/onboardings/71055268-0b35-4dac-a0d4-344d88eef00f/milestones",
        "/wfr/staff?role=credit",
        "/wfr/cases",  # the console views (worker /cases)
    ):
        reached = len(worker)
        assert (await client.get(path)).status_code == 200, path
        assert len(worker) == reached + 1, path
    # a method the worker does not have for that route is refused here, with Allow
    before = len(worker)
    refused = await client.delete("/wfr/cases", headers=ORIGIN)
    assert refused.status_code == 405 and "GET" in refused.headers["allow"]
    assert (await client.patch("/wfr/events", headers=ORIGIN)).status_code == 405
    assert len(worker) == before
    for path in (
        "/wfr/health",
        "/wfr/tasks/../health",
        "/wfr//tasks",
        "/wfr/%2e%2e/health",
    ):
        assert (await client.get(path)).status_code == 404, path
    assert len(worker) == before


async def test_the_console_configurator_calls_go_to_the_configurator_service(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
    runner_routes: None,
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "roles.manage")
    sign_in()
    # roles.manage alone reaches the runner, but not the definition: that needs its own permission
    assert (await client.get("/wfr/tasks")).status_code == 200
    reached = len(worker)
    assert (await client.get("/wfr/configurator/workflows")).status_code == 403
    assert len(worker) == reached
    await _grant(engine, EMAIL, "configurator.access")
    assert worker[-1].url.host == "worker.test"
    assert worker[-1].headers["x-service-token"] == TOKEN
    faked = "00000000-0000-0000-0000-00000000dead"
    got = await client.get("/wfr/configurator/workflows", headers={"X-Actor-Uid": faked})
    assert got.status_code == 200
    assert worker[-1].url.host == "configurator.test"
    assert worker[-1].url.path == "/configurator/workflows"
    assert worker[-1].headers["x-service-token"] == CONFIG_TOKEN
    # the person the BFF signed in is always named, never the browser's word and never nobody
    assert worker[-1].headers["x-actor-uid"] not in ("", faked, "None")
    assert [v for k, v in worker[-1].headers.multi_items() if k.lower() == "x-actor-uid"] == [
        worker[-1].headers["x-actor-uid"]
    ]
    assert "x-tenant-scope" not in worker[-1].headers


async def test_without_configurator_settings_the_definition_is_not_reachable(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    worker: list[httpx.Request],
    runner_routes: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await provision(engine)
    await _grant(engine, EMAIL, "roles.manage")
    await _grant(engine, EMAIL, "configurator.access")
    sign_in()
    monkeypatch.delenv("CONFIGURATOR_SERVICE_TOKEN")
    assert (await client.get("/wfr/configurator/workflows")).status_code == 503
    # the worker's calls are not affected
    assert (await client.get("/wfr/tasks")).status_code == 200
    assert all(r.url.host != "configurator.test" for r in worker)


async def test_a_case_action_is_gated_relayed_and_a_404_stays_404(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = "55555555-5555-5555-5555-555555555555"
    url = f"/workflow/cases/{case}/actions"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            404,
            json={"error": {"code": "case_not_found", "message": "No such case"}},
            headers={"content-type": "application/json"},
        )

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://worker.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", TOKEN)
    app.dependency_overrides[get_worker_client] = _client
    try:
        uid = await provision(engine)
        sign_in()
        body = {"action": "hold", "reason": "customer_request", "actor": "x"}
        assert (await client.post(url, json=body, headers=ORIGIN)).status_code == 403
        assert seen == []
        await _grant(engine, EMAIL, "case.hold")
        assert (await client.post(url, json=body, headers=ORIGIN)).status_code == 404
    finally:
        app.dependency_overrides.pop(get_worker_client, None)
    assert seen[0].url.path == f"/cases/{case}/actions"
    assert "actor" not in json.loads(seen[0].content)
    assert seen[0].headers["x-actor-uid"] == uid
