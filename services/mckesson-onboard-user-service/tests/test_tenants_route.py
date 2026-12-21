"""``POST /tenants`` (the workflow runner makes a case's customer tenant) and who may call it."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.callers import BFF_INTERNAL, INVITATION_SERVICE, WORKFLOW_RUNNER
from app.deps import get_repository
from app.errors import ApiError
from app.main import create_app
from app.schemas import TenantCreate, TenantLinkCreate
from testing.helpers import TEST_SERVICE_TOKENS, make_settings

BODY = {"tenant_code": "SITE_ONE", "name": "Patel Ophthalmology"}


@dataclass
class FakeTenants:
    tenants: dict[str, Any] = field(default_factory=dict)
    last_actor: uuid.UUID | None = None

    async def external_tenants_named(self, name: str) -> list[Any]:
        wanted = name.strip().lower()
        return [t for t in self.tenants.values() if t.name.strip().lower() == wanted]

    async def ensure_external_tenant(
        self, code: str, name: str, actor: uuid.UUID | None
    ) -> tuple[Any, bool]:
        self.last_actor = actor
        existing = self.tenants.get(code)
        if existing is not None:
            if existing.tenant_type != "external":
                raise ApiError(409, "tenant_code_taken", "This tenant code already belongs ...")
            return existing, False
        tenant = SimpleNamespace(
            uid=uuid.uuid4(), tenant_code=code, tenant_type="external", name=name, status="active"
        )
        self.tenants[code] = tenant
        return tenant, True


@pytest.fixture
def repo() -> FakeTenants:
    return FakeTenants()


@pytest.fixture
def client(repo: FakeTenants) -> Iterator[TestClient]:
    app = create_app(make_settings())
    app.dependency_overrides[get_repository] = lambda: repo
    yield TestClient(app, headers={"x-service-token": TEST_SERVICE_TOKENS[WORKFLOW_RUNNER]})


def test_a_new_tenant_is_201_and_says_it_was_created(client: TestClient) -> None:
    response = client.post("/tenants", json=BODY)
    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert (body["tenant_code"], body["name"], body["tenant_type"], body["status"]) == (
        "SITE_ONE",
        "Patel Ophthalmology",
        "external",
        "active",
    )


def test_the_same_code_again_is_200_with_the_same_tenant_and_the_name_untouched(
    client: TestClient,
) -> None:
    first = client.post("/tenants", json=BODY).json()
    again = client.post("/tenants", json={**BODY, "name": "Another name"})
    assert again.status_code == 200
    assert again.json()["uid"] == first["uid"]
    assert again.json()["created"] is False
    assert again.json()["name"] == "Patel Ophthalmology"


def test_a_code_that_belongs_to_an_internal_tenant_is_409(
    client: TestClient, repo: FakeTenants
) -> None:
    repo.tenants["PS"] = SimpleNamespace(uid=uuid.uuid4(), tenant_type="internal")
    response = client.post("/tenants", json={"tenant_code": "PS", "name": "x"})
    assert response.status_code == 409
    assert response.json()["code"] == "tenant_code_taken"


def test_the_actor_header_reaches_the_repository(client: TestClient, repo: FakeTenants) -> None:
    actor = uuid.uuid4()
    client.post("/tenants", json=BODY, headers={"X-Actor-Uid": str(actor)})
    assert repo.last_actor == actor


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"tenant_code": "SITE_ONE"},
        {"name": "x"},
        {"tenant_code": "lower", "name": "x"},
        {"tenant_code": "A" * 26, "name": "x"},
        {"tenant_code": "SITE_ONE", "name": ""},
        {"tenant_code": "SITE_ONE", "name": "x" * 201},
        {"tenant_code": "SITE_ONE", "name": "x", "tenant_type": "internal"},  # extra field
    ],
)
def test_a_bad_body_is_422(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post("/tenants", json=body).status_code == 422


@pytest.mark.parametrize("caller", [BFF_INTERNAL, INVITATION_SERVICE])
def test_only_the_workflow_runner_may_make_a_tenant(caller: str) -> None:
    app = create_app(make_settings())
    response = TestClient(app, raise_server_exceptions=False).post(
        "/tenants", json=BODY, headers={"x-service-token": TEST_SERVICE_TOKENS[caller]}
    )
    assert response.status_code == 403


def test_the_schemas_trim_the_name_and_take_an_optional_tenant_name() -> None:
    assert TenantCreate(tenant_code="SITE_ONE", name="  Patel  ").name == "Patel"
    link = TenantLinkCreate(tenant_code="SITE_ONE", create_tenant=True, tenant_name="Patel")
    assert link.tenant_name == "Patel"
    assert TenantLinkCreate(tenant_code="SITE_ONE").tenant_name is None
    with pytest.raises(ValidationError):
        TenantLinkCreate(tenant_code="SITE_ONE", tenant_name="")


def test_a_name_search_ignores_case_and_edge_spaces(client: TestClient) -> None:
    client.post("/tenants", json=BODY)
    found = client.get("/tenants/by-name", params={"name": "  patel OPHTHALMOLOGY "})
    assert found.status_code == 200
    assert [t["tenant_code"] for t in found.json()["items"]] == ["SITE_ONE"]


def test_a_name_search_with_no_match_is_an_empty_list(client: TestClient) -> None:
    client.post("/tenants", json=BODY)
    found = client.get("/tenants/by-name", params={"name": "Somebody else"})
    assert found.status_code == 200
    assert found.json() == {"items": []}
