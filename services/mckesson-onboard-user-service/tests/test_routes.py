"""Route behaviour with the repository replaced by a fake: no database involved."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.deps import get_repository
from app.errors import LastTenantError
from app.main import create_app
from app.repository import BounceOutcome, BounceResult, StatusResult
from app.schemas import UserCreate
from testing.helpers import RouteCallerClient, make_settings

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class FakeUser:
    uid: uuid.UUID
    user_type: str
    email: str
    display_name: str
    status: str = "active"
    last_login_at: datetime | None = None
    created_at: datetime = NOW
    updated_at: datetime = NOW
    created_by: uuid.UUID | None = None
    updated_by: uuid.UUID | None = None
    addon_info: Any = None
    tenant_links: list[Any] = field(default_factory=list)


@dataclass
class FakeRepository:
    users: dict[uuid.UUID, FakeUser] = field(default_factory=dict)
    last_actor: uuid.UUID | None = None

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> FakeUser:
        assert data.tenant_uid is not None
        self.last_actor = actor
        user = FakeUser(uuid.uuid4(), data.user_type, data.email, data.display_name)
        user.tenant_links = [SimpleNamespace(tenant_uid=data.tenant_uid, created_at=NOW)]
        user.created_by = actor
        self.users[user.uid] = user
        return user

    async def get(self, uid: uuid.UUID) -> FakeUser | None:
        return self.users.get(uid)

    async def update(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> FakeUser | None:
        user = self.users.get(uid)
        if user is not None:
            for key, value in changes.items():
                setattr(user, key, value)
        return user

    async def set_status(
        self, uid: uuid.UUID, status: str, actor: uuid.UUID | None
    ) -> StatusResult:
        before = self.users.get(uid)
        changed = before is not None and before.status != status
        return StatusResult(await self.update(uid, {"status": status}, actor), changed)

    async def mark_invited(self, uid: uuid.UUID, actor: uuid.UUID | None) -> StatusResult:
        user = self.users.get(uid)
        if user is None or user.user_type != "external":
            return StatusResult(None, False)
        self.last_actor = actor
        if user.status != "pending_approval":
            return StatusResult(user, False)
        user.status = "invited"
        return StatusResult(user, True)

    async def add_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> FakeUser | None:
        user = self.users.get(uid)
        if user is not None:
            self.last_actor = actor
            user.tenant_links.append(SimpleNamespace(tenant_uid=tenant_uid, created_at=NOW))
        return user

    async def mark_invitation_bounced(
        self,
        email: str,
        okta_event_id: str,
        occurred_at: datetime | None,
        actor: uuid.UUID | None,
    ) -> BounceResult:
        self.last_actor = actor
        for user in self.users.values():
            if user.email.lower() == email.lower() and user.status == "invited":
                user.addon_info = SimpleNamespace(
                    okta_login=user.email,
                    okta_user_id=None,
                    okta_status=None,
                    okta_created_at=None,
                    okta_activated_at=None,
                    sync_state="pending",
                    last_synced_at=None,
                    is_primary=False,
                    invitation_bounced_at=occurred_at or NOW,
                    invitation_bounce_event_id=okta_event_id,
                )
                return BounceResult(user, BounceOutcome.RECORDED)
        return BounceResult(None, BounceOutcome.NOT_FOUND)

    async def clear_invitation_bounce(
        self, uid: uuid.UUID, actor: uuid.UUID | None
    ) -> FakeUser | None:
        self.last_actor = actor
        user = self.users.get(uid)
        if user is None or user.addon_info is None:
            return None
        user.addon_info.invitation_bounced_at = None
        user.addon_info.invitation_bounce_event_id = None
        return user

    async def remove_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None = None
    ) -> bool:
        user = self.users.get(uid)
        if user is None:
            return False
        remaining = [link for link in user.tenant_links if link.tenant_uid != tenant_uid]
        if len(remaining) == len(user.tenant_links):
            return False
        if not remaining:
            raise LastTenantError
        user.tenant_links = remaining
        return True


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def client(repo: FakeRepository) -> Iterator[TestClient]:
    app = create_app(make_settings())
    app.dependency_overrides[get_repository] = lambda: repo
    yield RouteCallerClient(app)


BODY = {"user_type": "internal", "email": "a@mckesson.com", "display_name": "A"}


def test_post_returns_201_and_location(client: TestClient) -> None:
    response = client.post("/users", json=BODY)
    assert response.status_code == 201
    uid = response.json()["uid"]
    assert response.headers["location"] == f"/users/{uid}"


def test_get_unknown_uid_is_404(client: TestClient) -> None:
    response = client.get(f"/users/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_get_malformed_uid_is_422(client: TestClient) -> None:
    assert client.get("/users/abc").status_code == 422


def test_post_passes_actor_header_to_repository(client: TestClient, repo: FakeRepository) -> None:
    actor = uuid.uuid4()
    client.post("/users", json=BODY, headers={"X-Actor-Uid": str(actor)})
    assert repo.last_actor == actor


def test_post_invalid_actor_header_is_422(client: TestClient) -> None:
    assert client.post("/users", json=BODY, headers={"X-Actor-Uid": "nope"}).status_code == 422


def test_list_limit_over_100_is_422(client: TestClient) -> None:
    assert client.get("/users", params={"limit": 101}).status_code == 422


def test_list_limit_zero_is_422(client: TestClient) -> None:
    assert client.get("/users", params={"limit": 0}).status_code == 422


def test_list_negative_offset_is_422(client: TestClient) -> None:
    assert client.get("/users", params={"offset": -1}).status_code == 422


def test_list_bad_status_is_422(client: TestClient) -> None:
    assert client.get("/users", params={"status": "bogus"}).status_code == 422


def test_patch_empty_body_is_422(client: TestClient) -> None:
    assert client.patch(f"/users/{uuid.uuid4()}", json={}).status_code == 422


@pytest.mark.parametrize("field", ["tenant_uid", "user_type"])
def test_patch_immutable_field_is_422(client: TestClient, field: str) -> None:
    body = {"display_name": "B", field: str(uuid.uuid4())}
    assert client.patch(f"/users/{uuid.uuid4()}", json=body).status_code == 422


def test_patch_unknown_uid_is_404(client: TestClient) -> None:
    response = client.patch(f"/users/{uuid.uuid4()}", json={"display_name": "B"})
    assert response.status_code == 404


def test_delete_unknown_uid_is_404(client: TestClient) -> None:
    assert client.delete(f"/users/{uuid.uuid4()}").status_code == 404


def test_enable_unknown_uid_is_404(client: TestClient) -> None:
    assert client.post(f"/users/{uuid.uuid4()}/enable").status_code == 404


def test_post_returns_the_first_tenant_as_tenant_uids(client: TestClient) -> None:
    tenant = uuid.uuid4()
    body = {
        "user_type": "external",
        "tenant_uid": str(tenant),
        "email": "a@x.com",
        "display_name": "A",
    }
    assert client.post("/users", json=body).json()["tenant_uids"] == [str(tenant)]


def test_response_has_tenant_uids_and_no_tenant_uid_or_links(client: TestClient) -> None:
    body = client.post("/users", json=BODY).json()
    assert "tenant_uids" in body
    assert "tenant_uid" not in body
    assert "tenant_links" not in body


def test_add_tenant_returns_both_tenants_and_passes_the_actor(
    client: TestClient, repo: FakeRepository
) -> None:
    user = client.post("/users", json=BODY).json()
    other, actor = uuid.uuid4(), uuid.uuid4()
    response = client.post(
        f"/users/{user['uid']}/tenants",
        json={"tenant_uid": str(other)},
        headers={"X-Actor-Uid": str(actor)},
    )
    assert response.status_code == 200
    assert response.json()["tenant_uids"][-1] == str(other)
    assert len(response.json()["tenant_uids"]) == 2
    assert repo.last_actor == actor


def test_add_tenant_unknown_user_is_404(client: TestClient) -> None:
    response = client.post(f"/users/{uuid.uuid4()}/tenants", json={"tenant_uid": str(uuid.uuid4())})
    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"tenant_uid": "nope"},
        {"tenant_uid": None},
        {"tenant_uid": str(uuid.uuid4()), "tenant_code": "SITE_ONE"},  # both
        {"tenant_code": "not a code"},
        {"tenant_uid": str(uuid.uuid4()), "create_tenant": True},  # a uid cannot create a tenant
    ],
)
def test_add_tenant_bad_body_is_422(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post(f"/users/{uuid.uuid4()}/tenants", json=body).status_code == 422


def test_remove_tenant_is_204_and_the_last_one_is_409(client: TestClient) -> None:
    user = client.post("/users", json=BODY).json()
    first = user["tenant_uids"][0]
    other = str(uuid.uuid4())
    client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": other})
    assert client.delete(f"/users/{user['uid']}/tenants/{other}").status_code == 204
    last = client.delete(f"/users/{user['uid']}/tenants/{first}")
    assert last.status_code == 409
    assert last.json()["code"] == "last_tenant"


def test_remove_tenant_unknown_user_or_membership_is_404(client: TestClient) -> None:
    assert client.delete(f"/users/{uuid.uuid4()}/tenants/{uuid.uuid4()}").status_code == 404
    user = client.post("/users", json=BODY).json()
    assert client.delete(f"/users/{user['uid']}/tenants/{uuid.uuid4()}").status_code == 404


BOUNCE = {"email": "Invitee@Acme.com", "okta_event_id": "evt-1"}


def _invited(repo: FakeRepository, email: str = "invitee@acme.com") -> FakeUser:
    user = FakeUser(uuid.uuid4(), "external", email, "Invitee", status="invited")
    repo.users[user.uid] = user
    return user


def test_invitation_bounce_is_recorded_on_the_invited_user(
    client: TestClient, repo: FakeRepository
) -> None:
    user = _invited(repo)
    response = client.post(
        "/users/invitation-bounces",
        json={**BOUNCE, "occurred_at": "2026-11-30T14:26:04Z"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["uid"] == str(user.uid)
    assert body["addon_info"]["invitation_bounce_event_id"] == "evt-1"
    assert body["addon_info"]["invitation_bounced_at"].startswith("2026-11-30T14:26:04")


def test_invitation_bounce_without_a_pending_invitation_is_404(client: TestClient) -> None:
    response = client.post("/users/invitation-bounces", json=BOUNCE)
    assert response.status_code == 404
    assert response.json()["code"] == "no_invitation"


@pytest.mark.parametrize(
    "body",
    [
        {"okta_event_id": "evt-1"},
        {"email": "not-an-email", "okta_event_id": "evt-1"},
        {"email": "a@acme.com"},
        {"email": "a@acme.com", "okta_event_id": "  "},
        {**BOUNCE, "extra": 1},
        {**BOUNCE, "occurred_at": "2026-11-30T14:26:04"},  # no timezone
        {**BOUNCE, "occurred_at": "yesterday"},
    ],
)
def test_invitation_bounce_with_a_bad_body_is_422(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post("/users/invitation-bounces", json=body).status_code == 422


def test_invitation_bounce_passes_the_actor(client: TestClient, repo: FakeRepository) -> None:
    _invited(repo)
    actor = uuid.uuid4()
    client.post("/users/invitation-bounces", json=BOUNCE, headers={"X-Actor-Uid": str(actor)})
    assert repo.last_actor == actor


def test_clearing_a_recorded_bounce_is_204(client: TestClient, repo: FakeRepository) -> None:
    user = _invited(repo)
    client.post("/users/invitation-bounces", json=BOUNCE)
    actor = uuid.uuid4()

    response = client.delete(
        f"/users/{user.uid}/invitation-bounce", headers={"X-Actor-Uid": str(actor)}
    )

    assert response.status_code == 204
    assert user.addon_info.invitation_bounced_at is None
    assert user.addon_info.invitation_bounce_event_id is None
    assert repo.last_actor == actor


def test_clearing_the_bounce_of_an_unknown_user_is_404(client: TestClient) -> None:
    response = client.delete(f"/users/{uuid.uuid4()}/invitation-bounce")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def _external(repo: FakeRepository, status: str) -> FakeUser:
    user = FakeUser(uuid.uuid4(), "external", "contact@acme.com", "Contact", status=status)
    repo.users[user.uid] = user
    return user


def test_inviting_a_pending_user_marks_them_invited(
    client: TestClient, repo: FakeRepository
) -> None:
    user = _external(repo, "pending_approval")
    actor = uuid.uuid4()

    response = client.post(f"/users/{user.uid}/invite", headers={"X-Actor-Uid": str(actor)})

    assert response.status_code == 200
    assert response.json()["status"] == "invited"
    assert user.status == "invited"
    assert repo.last_actor == actor


def test_inviting_an_already_invited_user_is_a_200_and_changes_nothing(
    client: TestClient, repo: FakeRepository
) -> None:
    user = _external(repo, "invited")

    response = client.post(f"/users/{user.uid}/invite")

    assert response.status_code == 200
    assert response.json()["status"] == "invited"


@pytest.mark.parametrize("status", ["active", "disabled"])
def test_inviting_a_user_who_is_not_waiting_for_an_invitation_is_a_409(
    client: TestClient, repo: FakeRepository, status: str
) -> None:
    user = _external(repo, status)

    response = client.post(f"/users/{user.uid}/invite")

    assert response.status_code == 409
    assert response.json()["code"] == "not_pending_approval"
    assert user.status == status


def test_inviting_an_unknown_user_is_a_404(client: TestClient) -> None:
    response = client.post(f"/users/{uuid.uuid4()}/invite")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_inviting_an_internal_user_is_a_404(client: TestClient, repo: FakeRepository) -> None:
    staff = FakeUser(
        uuid.uuid4(), "internal", "staff@mckesson.com", "Staff", status="pending_approval"
    )
    repo.users[staff.uid] = staff

    response = client.post(f"/users/{staff.uid}/invite")

    assert response.status_code == 404
    assert staff.status == "pending_approval"


# --- the audit record of a change (MPL-1184) --------------------------------------------------


def test_a_status_change_is_audited_with_old_and_new_status_and_who(
    client: TestClient, repo: FakeRepository, audit_records: list[Any]
) -> None:
    user = _external(repo, "pending_approval")
    actor = uuid.uuid4()

    client.post(f"/users/{user.uid}/invite", headers={"X-Actor-Uid": str(actor)})

    (record,) = audit_records
    assert (record.action, record.entity_type, record.entity_uid) == (
        "status_change",
        "user",
        str(user.uid),
    )
    assert record.old_values["status"] == "pending_approval"
    assert record.new_values["status"] == "invited"
    assert "status" in record.changed_fields
    assert record.actor.user_uid == actor
    assert record.actor.service is not None


def test_personal_data_is_not_stored_in_the_audit_record(
    client: TestClient, repo: FakeRepository, audit_records: list[Any]
) -> None:
    user = _external(repo, "active")

    response = client.patch(f"/users/{user.uid}", json={"display_name": "Someone Else"})

    assert response.status_code == 200
    (record,) = audit_records
    assert record.changed_fields == ["display_name"]
    assert record.old_values["display_name"] == record.new_values["display_name"] == "[redacted]"
    assert record.old_values["email"] == "[redacted]"


def test_nothing_is_audited_when_the_request_changes_nothing_or_fails(
    client: TestClient, repo: FakeRepository, audit_records: list[Any]
) -> None:
    invited = _external(repo, "invited")
    client.post(f"/users/{invited.uid}/invite")  # already invited: a retry
    client.patch(f"/users/{uuid.uuid4()}", json={"display_name": "x"})  # unknown user: 404

    assert audit_records == []


def test_no_email_or_okta_id_is_stored_in_the_audit_record(
    client: TestClient, repo: FakeRepository, audit_records: list[Any]
) -> None:
    user = _external(repo, "pending_approval")
    user.addon_info = SimpleNamespace(
        okta_login=user.email,  # the Okta login is the email address
        okta_user_id="00uSECRETID",
        okta_status=None,
        okta_created_at=None,
        okta_activated_at=None,
        sync_state="pending",
        last_synced_at=None,
        is_primary=True,
        invitation_bounced_at=None,
        invitation_bounce_event_id="evt-123",
    )

    client.post(f"/users/{user.uid}/invite")

    (record,) = audit_records
    stored = f"{record.old_values} {record.new_values}"
    assert user.email not in stored
    assert "00uSECRETID" not in stored
    assert "evt-123" not in stored
    assert record.new_values["is_primary"] is True
