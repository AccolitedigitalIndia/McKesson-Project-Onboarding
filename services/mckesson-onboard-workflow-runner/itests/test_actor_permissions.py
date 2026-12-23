"""Who may do what on the worker's staff routes (ADR-0007): the staff BFF names the person it signed
in (``X-Actor-Uid``) and the worker reads their permissions from the database on every call.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.deps import staff_permissions
from app.permissions import VIEW
from itests.helpers import (  # noqa: F401  (fixtures)
    build_client,
    db,
)

STAFF_ROUTES = [
    ("GET", "/tasks"),
    ("GET", "/staff?role=onboarding.specialist"),
    ("POST", f"/tasks/{uuid.uuid4()}/approve"),
    ("POST", f"/tasks/{uuid.uuid4()}/assign"),
    ("POST", f"/outbox/{uuid.uuid4()}/retry"),
    ("GET", f"/onboardings/{uuid.uuid4()}/milestones"),
    ("GET", f"/cases/{uuid.uuid4()}/view"),
    ("POST", "/documents/upload"),
    ("GET", "/configurator/settings/intake/independent_pharmacy"),
    ("PUT", "/configurator/settings/intake/independent_pharmacy"),
    ("GET", "/configurator/settings/document-types"),
    ("GET", "/configurator/settings/document-types/w_9"),
    ("PUT", "/configurator/settings/document-types/w_9/rule"),
    ("POST", "/configurator/settings/document-types/w_9/rule/1/publish"),
]


@pytest.mark.parametrize(("method", "path"), STAFF_ROUTES)
async def test_a_call_that_names_no_person_is_refused(
    db: AsyncConnection,  # noqa: F811
    method: str,
    path: str,
) -> None:
    async with build_client(db, actor=None) as client:
        response = await client.request(method, path, json={})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "actor_required"


@pytest.mark.parametrize(("method", "path"), STAFF_ROUTES)
async def test_a_person_who_holds_no_permission_is_refused(
    db: AsyncConnection,  # noqa: F811
    method: str,
    path: str,
) -> None:
    async with build_client(db, permissions=frozenset()) as client:
        response = await client.request(method, path, json={})
    assert response.status_code == 403
    assert response.json()["error"]["reference"] == response.headers["x-request-id"]


async def test_a_reader_can_read_but_not_act(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, permissions=frozenset(VIEW[:1])) as reader:
        assert (await reader.get("/tasks")).status_code == 200
        assert (await reader.post(f"/tasks/{uuid.uuid4()}/approve", json={})).status_code == 403
        assert (await reader.post(f"/outbox/{uuid.uuid4()}/retry")).status_code == 403


async def test_the_database_decides_when_the_permission_is_not_faked(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The real lookup: a person who holds no role (the test person here) holds nothing."""
    async with build_client(db) as client:
        client._transport.app.state.permission_loader = staff_permissions  # type: ignore[attr-defined]
        refused = await client.get("/tasks")
        unknown = await client.get("/tasks", headers={"X-Actor-Uid": str(uuid.uuid4())})
    assert refused.status_code == 403 and unknown.status_code == 403


async def test_a_bad_actor_header_is_a_400_and_a_failing_lookup_is_never_an_allow(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        assert (await client.get("/tasks", headers={"X-Actor-Uid": "nobody"})).status_code == 400

        async def broken(_uid: uuid.UUID) -> frozenset[str]:
            raise ConnectionError("down")

        client._transport.app.state.permission_loader = broken  # type: ignore[attr-defined]
        assert (await client.get("/tasks")).status_code == 503


async def test_the_local_runner_has_no_person_and_is_allowed_only_while_it_is_switched_on(
    db: AsyncConnection,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    async with build_client(db, actor=None, console_api_enabled=True) as runner:
        assert (await runner.get("/tasks")).status_code == 200
    async with build_client(db, actor=None) as other:
        assert (await other.get("/tasks")).status_code == 400


@pytest.mark.parametrize("environment", ["dev", "qa", "", "prod"])
async def test_a_call_with_no_person_is_refused_outside_a_local_machine(
    db: AsyncConnection,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
) -> None:
    """The console API is on in dev and QA, but a call that names nobody is not let through there:
    it has no permission check at all, so it must not exist where real people work."""
    monkeypatch.setenv("ENVIRONMENT", environment)
    async with build_client(db, actor=None, console_api_enabled=True) as runner:
        for path in ("/tasks", "/cases", "/inbox"):
            response = await runner.get(path)
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "actor_required"
