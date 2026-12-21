"""ADR-0005 for the workflow runner's read routes: one line with counts or ids on success, a
warning on refused input, never a name, an email or a display name. Also: a time without a zone
is a 422."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.callers import WORKFLOW_RUNNER
from app.deps import get_access_repository, get_repository
from app.main import create_app
from app.repository import ContactMembership
from testing.helpers import TEST_SERVICE_TOKENS, events, make_settings

TENANT = uuid.uuid4()
USER = uuid.uuid4()
NAME = "Dr. Amit Patel"  # a display name: it must never reach a log line


@dataclass
class FakeRepo:
    members: dict[uuid.UUID, ContactMembership] = field(default_factory=dict)
    tenants: dict[uuid.UUID, Any] = field(default_factory=dict)

    async def bounced_invitations(self, limit: int, after: Any) -> list[Any]:
        return []

    async def display_names(self, uids: list[uuid.UUID]) -> list[tuple[uuid.UUID, str]]:
        return [(u, NAME) for u in uids]

    async def contact_membership(self, uid: uuid.UUID) -> ContactMembership | None:
        return self.members.get(uid)

    async def get_tenant(self, uid: uuid.UUID) -> Any:
        return self.tenants.get(uid)

    async def list_tenants(self, uids: list[uuid.UUID]) -> list[Any]:
        return [self.tenants[u] for u in uids if u in self.tenants]

    async def ensure_external_tenant(self, code: str, name: str, actor: Any) -> tuple[Any, bool]:
        tenant = SimpleNamespace(
            uid=uuid.uuid4(), tenant_code=code, tenant_type="external", name=name, status="active"
        )
        return tenant, True


@dataclass
class FakeAccess:
    async def role_types(self, role: str) -> set[Any]:
        return set()

    async def role_members(self, role: str, tenant_uids: list[uuid.UUID] | None) -> list[Any]:
        return [(USER, NAME)]

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        return True


@pytest.fixture
def client() -> TestClient:
    repo = FakeRepo(
        members={USER: ContactMembership(USER, "active", True, [TENANT])},
        tenants={
            TENANT: SimpleNamespace(
                uid=TENANT, tenant_code="SITE", tenant_type="external", name="Site", status="active"
            )
        },
    )
    app = create_app(make_settings())
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_access_repository] = lambda: FakeAccess()
    return TestClient(app, headers={"x-service-token": TEST_SERVICE_TOKENS[WORKFLOW_RUNNER]})


def logged(
    client: TestClient, method: str, url: str, **kw: Any
) -> tuple[Any, list[dict[str, Any]]]:
    with capture_logs() as logs:
        response = client.request(method, url, **kw)
    return response, logs


def named(logs: list[dict[str, Any]], event: str) -> dict[str, Any]:
    found = [e for e in logs if e["event"] == event]
    assert len(found) == 1, (event, [e["event"] for e in logs])
    return found[0]


def test_the_bounce_list_logs_a_count(client: TestClient) -> None:
    response, logs = logged(client, "GET", "/users/invitation-bounces")
    assert response.status_code == 200
    entry = named(logs, "invitation_bounces_listed")
    assert entry["returned"] == 0 and entry["continued"] is False and entry["duration_ms"] >= 0


def test_a_time_without_a_zone_is_a_422_and_is_logged(client: TestClient) -> None:
    response, logs = logged(
        client,
        "GET",
        "/users/invitation-bounces",
        params={"after_at": "2026-01-01T00:00:00", "after_uid": str(USER)},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "after_naive"
    assert named(logs, "request_refused")["reason"] == "after_naive"


def test_a_time_with_a_zone_is_accepted(client: TestClient) -> None:
    response, logs = logged(
        client,
        "GET",
        "/users/invitation-bounces",
        params={"after_at": "2026-01-01T00:00:00Z", "after_uid": str(USER)},
    )
    assert response.status_code == 200
    assert named(logs, "invitation_bounces_listed")["continued"] is True


def test_after_at_without_after_uid_is_refused_and_logged(client: TestClient) -> None:
    response, logs = logged(
        client, "GET", "/users/invitation-bounces", params={"after_at": "2026-01-01T00:00:00Z"}
    )
    assert response.status_code == 422
    assert named(logs, "request_refused")["reason"] == "after_incomplete"


def test_display_names_log_counts_and_never_a_name(client: TestClient) -> None:
    response, logs = logged(client, "GET", "/users/display-names", params={"uids": str(USER)})
    assert response.status_code == 200
    entry = named(logs, "display_names_read")
    assert (entry["requested"], entry["returned"]) == (1, 1)
    assert NAME not in repr(logs)


@pytest.mark.parametrize(
    ("uids", "reason"),
    [("not-an-id", "invalid_uids")],
)
def test_bad_display_name_input_is_refused_and_logged(
    client: TestClient, uids: str, reason: str
) -> None:
    response, logs = logged(client, "GET", "/users/display-names", params={"uids": uids})
    assert response.status_code == 422
    assert named(logs, "request_refused")["reason"] == reason


def test_the_membership_read_logs_the_id_and_whether_it_was_found(client: TestClient) -> None:
    response, logs = logged(client, "GET", f"/users/{USER}/membership")
    assert response.status_code == 200
    assert named(logs, "contact_membership_read")["found"] is True
    response, logs = logged(client, "GET", f"/users/{uuid.uuid4()}/membership")
    assert response.status_code == 404
    assert named(logs, "contact_membership_read")["found"] is False


def test_the_staff_check_logs_the_ids_and_the_answer(client: TestClient) -> None:
    response, logs = logged(
        client, "GET", f"/users/{USER}/staff-check", params={"tenant_uid": str(TENANT)}
    )
    assert response.status_code == 200
    entry = named(logs, "staff_check_done")
    assert entry["eligible"] is True and entry["user_uid"] == USER


def test_role_members_log_the_role_and_counts_never_a_name(client: TestClient) -> None:
    response, logs = logged(
        client,
        "GET",
        "/role-members",
        params={"role": "credit.team_lead", "tenant_uids": str(TENANT)},
    )
    assert response.status_code == 200
    entry = named(logs, "role_members_listed")
    assert (entry["role"], entry["tenant_count"], entry["returned"]) == ("credit.team_lead", 1, 1)
    assert NAME not in repr(logs)


@pytest.mark.parametrize(
    ("tenant_uids", "reason"),
    [("not-an-id", "invalid_uids")],
)
def test_bad_role_member_input_is_refused_and_logged(
    client: TestClient, tenant_uids: str, reason: str
) -> None:
    response, logs = logged(
        client,
        "GET",
        "/role-members",
        params={"role": "credit.team_lead", "tenant_uids": tenant_uids},
    )
    assert response.status_code == 422
    assert named(logs, "request_refused")["reason"] == reason


def test_the_tenant_routes_log_counts_and_ids(client: TestClient) -> None:
    response, logs = logged(client, "GET", "/tenants", params={"uids": str(TENANT)})
    assert response.status_code == 200
    entry = named(logs, "tenants_listed")
    assert (entry["requested"], entry["returned"]) == (1, 1)
    response, logs = logged(client, "GET", f"/tenants/{TENANT}")
    assert response.status_code == 200
    assert named(logs, "tenant_read")["found"] is True
    response, logs = logged(client, "GET", "/tenants", params={"uids": "nope"})
    assert response.status_code == 422
    assert named(logs, "request_refused")["reason"] == "invalid_uids"


def test_a_created_tenant_logs_its_uid_and_code_but_not_its_name(client: TestClient) -> None:
    response, logs = logged(
        client, "POST", "/tenants", json={"tenant_code": "SITE_NEW", "name": "Patel Ophthalmology"}
    )
    assert response.status_code == 201
    entry = named(logs, "tenant_created")
    assert entry["tenant_code"] == "SITE_NEW" and entry["tenant_uid"] == uuid.UUID(
        response.json()["uid"]
    )
    assert "Patel Ophthalmology" not in repr(logs)
    assert events([entry])  # carries duration_ms
