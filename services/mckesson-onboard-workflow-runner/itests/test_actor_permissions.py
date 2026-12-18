"""Who may do what on the worker's staff routes (ADR-0007): the staff BFF names the person it signed
in (``X-Actor-Uid``) and the worker reads their permissions from the database on every call.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.deps import staff_permissions
from app.permissions import ACT, VIEW
from itests.helpers import (  # noqa: F401  (fixtures)
    TEST_ACTOR,
    build_client,
    db,
    one,
    rows,
)

STAFF_ROUTES = [
    ("GET", "/tasks"),
    ("GET", "/staff?role=onboarding.specialist"),
    ("POST", f"/tasks/{uuid.uuid4()}/approve"),
    ("POST", f"/tasks/{uuid.uuid4()}/assign"),
    ("POST", f"/outbox/{uuid.uuid4()}/retry"),
    ("GET", f"/onboardings/{uuid.uuid4()}/milestones"),
    ("GET", f"/cases/{uuid.uuid4()}/view"),
    ("GET", "/case-views"),
    ("PUT", "/case-views/credit/draft"),
    ("POST", "/documents/upload"),
    ("GET", "/configurator/workflows"),
    ("POST", f"/configurator/versions/{uuid.uuid4()}/publish"),
    ("GET", "/configurator/step2-settings"),
    ("GET", "/configurator/step2-settings/history"),
    ("PUT", "/configurator/step2-settings/timers"),
    ("PUT", "/configurator/step2-settings/link-lifetime"),
    ("PUT", "/configurator/step2-settings/sender"),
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


async def test_a_reader_can_read_but_not_act_or_change_the_workflow(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, permissions=frozenset(VIEW[:1])) as reader:
        assert (await reader.get("/tasks")).status_code == 200
        assert (await reader.post(f"/tasks/{uuid.uuid4()}/approve", json={})).status_code == 403
        assert (await reader.post(f"/outbox/{uuid.uuid4()}/retry")).status_code == 403
        assert (await reader.get("/configurator/workflows")).status_code == 403


async def test_a_person_who_may_act_but_not_configure_cannot_publish(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, permissions=frozenset(ACT)) as actor:
        response = await actor.post(f"/configurator/versions/{uuid.uuid4()}/publish")
    assert response.status_code == 403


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

        async def broken(_session: object, _uid: uuid.UUID) -> frozenset[str]:
            raise ConnectionError("down")

        client._transport.app.state.permission_loader = broken  # type: ignore[attr-defined]
        assert (await client.get("/tasks")).status_code == 503


async def test_the_local_runner_has_no_person_and_is_allowed_only_while_it_is_switched_on(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, actor=None, test_ui_enabled=True) as runner:
        assert (await runner.get("/tasks")).status_code == 200
    async with build_client(db, actor=None) as other:
        assert (await other.get("/tasks")).status_code == 400


async def test_a_draft_is_recorded_as_the_person_who_made_it_not_a_constant(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        made = await client.post("/configurator/workflows/onboarding_v2/draft")
        assert made.status_code == 200, made.text
        version = made.json()["version_id"]
    assert (
        await one(
            db, f"SELECT created_by::text FROM config.workflow_version WHERE uid = '{version}'"
        )
        == TEST_ACTOR
    )
    assert await rows(
        db,
        "SELECT DISTINCT created_by::text FROM config.workflow_step "
        f"WHERE workflow_version_uid = '{version}'",
    ) == [(TEST_ACTOR,)]


async def test_a_person_cannot_approve_the_draft_they_made(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """Separation of duties now holds for real people: the database refuses the author's own
    approval (before, the worker approved as a seeded second user)."""
    async with build_client(db) as client:
        version = (await client.post("/configurator/workflows/onboarding_v2/draft")).json()[
            "version_id"
        ]
        refused = await client.post(f"/configurator/versions/{version}/approve")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "approver_is_author"
    assert (
        await one(db, f"SELECT status FROM config.workflow_version WHERE uid = '{version}'")
        == "draft"
    )
