"""Route behaviour with the repository replaced by a fake: no database involved."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.deps import get_repository
from app.main import create_app
from app.schemas import UserCreate

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class FakeUser:
    uid: uuid.UUID
    user_type: str
    tenant_uid: uuid.UUID
    email: str
    display_name: str
    status: str = "active"
    last_login_at: datetime | None = None
    created_at: datetime = NOW
    updated_at: datetime = NOW
    created_by: uuid.UUID | None = None
    updated_by: uuid.UUID | None = None
    addon_info: Any = None


@dataclass
class FakeRepository:
    users: dict[uuid.UUID, FakeUser] = field(default_factory=dict)
    last_actor: uuid.UUID | None = None

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> FakeUser:
        assert data.tenant_uid is not None
        self.last_actor = actor
        user = FakeUser(
            uuid.uuid4(), data.user_type, data.tenant_uid, data.email, data.display_name
        )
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
    ) -> FakeUser | None:
        return await self.update(uid, {"status": status}, actor)


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def client(repo: FakeRepository) -> Iterator[TestClient]:
    app = create_app(Settings(database_url="postgresql://u:p@localhost:1/none"))
    app.dependency_overrides[get_repository] = lambda: repo
    yield TestClient(app)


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
