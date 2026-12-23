"""What the workflow runner may do through this service (review finding, ADR-0008).

The runner's key opens `POST /users`, `POST /users/{uid}/tenants`, `GET /users` and
`GET /role-members`. The service itself keeps it to customers: it can never make staff, add anyone
to an internal tenant (the super tenant sees every tenant's data) or list customers wholesale,
whatever the runner sends. The other callers keep their behaviour (pinned at the end).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mckesson_db import INTERNAL_TENANT_UID, PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.constants import RoleType, UserStatus
from sqlalchemy.exc import DataError, DBAPIError, OperationalError, ProgrammingError

from app.callers import BFF_INTERNAL, CONFIGURATOR_SERVICE, INVITATION_SERVICE, WORKFLOW_RUNNER
from app.deps import get_access_repository, get_repository
from app.main import create_app
from app.schemas import UserCreate
from testing.helpers import TEST_SERVICE_TOKENS, make_settings

NOW = datetime(2026, 1, 1, tzinfo=UTC)
CUSTOMER_TENANT = uuid.uuid4()
SUPER = INTERNAL_TENANT_UID
PS = PROVIDER_SOLUTIONS_TENANT_UID
TOKENS = {**TEST_SERVICE_TOKENS, CONFIGURATOR_SERVICE: "test-configurator-key-" + "g" * 40}


def tenant(uid: uuid.UUID, kind: str, code: str) -> Any:
    return SimpleNamespace(uid=uid, tenant_type=kind, tenant_code=code, name=code, status="active")


@dataclass
class FakeRepo:
    tenants: dict[uuid.UUID, Any] = field(default_factory=dict)
    users: dict[uuid.UUID, Any] = field(default_factory=dict)
    created: list[UserCreate] = field(default_factory=list)
    added: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)
    listed: list[dict[str, Any]] = field(default_factory=list)

    async def get_tenant(self, uid: uuid.UUID) -> Any:
        return self.tenants.get(uid)

    async def tenant_uid_for_code(
        self, code: str, *, create: bool, actor: Any, name: str | None = None
    ) -> tuple[uuid.UUID, bool]:
        for t in self.tenants.values():
            if t.tenant_code == code:
                return t.uid, False
        from app.errors import ApiError

        raise ApiError(422, "tenant_not_found", "No tenant has that tenant_code")

    async def get(self, uid: uuid.UUID) -> Any:
        return self.users.get(uid)

    async def create(self, data: UserCreate, actor: Any) -> Any:
        self.created.append(data)
        user = SimpleNamespace(
            uid=uuid.uuid4(),
            user_type=data.user_type,
            email=data.email,
            display_name=data.display_name,
            status=data.status or "active",
            last_login_at=None,
            created_at=NOW,
            updated_at=NOW,
            created_by=None,
            updated_by=None,
            addon_info=None,
            tenant_links=[
                SimpleNamespace(tenant_uid=data.tenant_uid or CUSTOMER_TENANT, created_at=NOW)
            ],
        )
        self.users[user.uid] = user
        return user

    async def add_tenant(self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: Any) -> Any:
        self.added.append((uid, tenant_uid))
        user = self.users.get(uid)
        if user is not None:
            user.tenant_links.append(SimpleNamespace(tenant_uid=tenant_uid, created_at=NOW))
        return user

    async def list_users(self, **kwargs: Any) -> tuple[list[Any], int]:
        self.listed.append(kwargs)
        return [], 0


@dataclass
class FakeAccess:
    role_kinds: dict[str, set[RoleType]] = field(default_factory=dict)
    asked: list[tuple[str, list[uuid.UUID] | None]] = field(default_factory=list)
    fail: bool = False
    error: Exception | None = None
    asked_access: list[uuid.UUID] = field(default_factory=list)

    async def role_types(self, role: str) -> set[RoleType]:
        return self.role_kinds.get(role, set())

    async def role_members(
        self, role: str, tenant_uids: list[uuid.UUID] | None
    ) -> list[tuple[uuid.UUID, str]]:
        self.asked.append((role, tenant_uids))
        return []

    async def access(self, uid: uuid.UUID, tenant_uid: uuid.UUID | None) -> Any:
        if self.error is not None:
            raise self.error
        if self.fail:
            raise OperationalError("select", {}, Exception("connection refused"))
        self.asked_access.append(uid)
        return ["role.x"], ["perm.y"]


@pytest.fixture
def repo() -> FakeRepo:
    r = FakeRepo()
    for t in (
        tenant(CUSTOMER_TENANT, "external", "SITE"),
        tenant(SUPER, "internal", "MCKESSON"),
        tenant(PS, "internal", "PS"),
    ):
        r.tenants[t.uid] = t
    return r


@pytest.fixture
def access() -> FakeAccess:
    return FakeAccess(role_kinds={"primary": {RoleType.EXTERNAL}, "reviewer": {RoleType.INTERNAL}})


@pytest.fixture
def app(repo: FakeRepo, access: FakeAccess) -> Any:
    app = create_app(make_settings(service_tokens=TOKENS))
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_access_repository] = lambda: access
    return app


def as_caller(app: Any, caller: str) -> TestClient:
    return TestClient(
        app, headers={"x-service-token": TOKENS[caller]}, raise_server_exceptions=False
    )


@pytest.fixture
def runner(app: Any) -> TestClient:
    return as_caller(app, WORKFLOW_RUNNER)


def contact(tenant_uid: uuid.UUID | str = CUSTOMER_TENANT, **extra: Any) -> dict[str, Any]:
    return {
        "user_type": "external",
        "tenant_uid": str(tenant_uid),
        "email": "dr@patel.com",
        "display_name": "Dr Patel",
        **extra,
    }


def staff_user(repo: FakeRepo) -> uuid.UUID:
    uid = uuid.uuid4()
    repo.users[uid] = SimpleNamespace(
        uid=uid,
        user_type="internal",
        email="s@mckesson.com",
        display_name="S",
        status="active",
        last_login_at=None,
        created_at=NOW,
        updated_at=NOW,
        created_by=None,
        updated_by=None,
        addon_info=None,
        tenant_links=[SimpleNamespace(tenant_uid=PS, created_at=NOW)],
    )
    return uid


def customer_user(repo: FakeRepo) -> uuid.UUID:
    uid = staff_user(repo)
    repo.users[uid].user_type = "external"
    return uid


# ── POST /users ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", [None, "pending_approval"])
def test_the_runner_creates_a_customer_contact_pending_approval(
    runner: TestClient, repo: FakeRepo, status: str | None
) -> None:
    body = contact() if status is None else contact(status=status)
    assert runner.post("/users", json=body).status_code == 201
    assert len(repo.created) == 1
    # stored as pending_approval even when the runner sent no status (the default is active)
    assert repo.created[0].status == UserStatus.PENDING_APPROVAL


def test_the_runner_cannot_make_an_active_contact(runner: TestClient, repo: FakeRepo) -> None:
    """An active primary contact holds `access.send_invitation` and can sign in: only the
    invitation steps activate an account, never a (possibly copied) runner key."""
    response = runner.post("/users", json=contact(status="active", is_primary=True))
    assert response.status_code == 422 and response.json()["code"] == "runner_status_refused"
    assert repo.created == []


def test_a_primary_contact_is_made_pending_approval(runner: TestClient, repo: FakeRepo) -> None:
    """The runner's start event names the contact as the primary one; pending, it holds no
    session and no permission, so `is_primary` itself is not limited."""
    assert runner.post("/users", json=contact(is_primary=True)).status_code == 201
    assert repo.created[0].is_primary is True
    assert repo.created[0].status == UserStatus.PENDING_APPROVAL


def test_the_runner_can_name_the_customer_tenant_by_code(
    runner: TestClient, repo: FakeRepo
) -> None:
    body = contact()
    del body["tenant_uid"]
    assert runner.post("/users", json={**body, "tenant_code": "SITE"}).status_code == 201


@pytest.mark.parametrize("tenant_uid", [None, SUPER, PS])
def test_the_runner_cannot_create_an_internal_user(
    runner: TestClient, repo: FakeRepo, tenant_uid: uuid.UUID | None
) -> None:
    """Otherwise a runner key makes active staff, even in the super tenant."""
    body: dict[str, Any] = {"user_type": "internal", "email": "x@mckesson.com", "display_name": "X"}
    if tenant_uid is not None:
        body["tenant_uid"] = str(tenant_uid)
    response = runner.post("/users", json=body)
    assert response.status_code == 422 and response.json()["code"] == "runner_external_only"
    assert repo.created == []


@pytest.mark.parametrize("tenant_uid", [SUPER, PS])
def test_the_runner_cannot_put_a_contact_in_an_internal_tenant(
    runner: TestClient, repo: FakeRepo, tenant_uid: uuid.UUID
) -> None:
    response = runner.post("/users", json=contact(tenant_uid))
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert repo.created == []


def test_the_runner_cannot_create_a_contact_in_a_tenant_that_does_not_exist(
    runner: TestClient, repo: FakeRepo
) -> None:
    response = runner.post("/users", json=contact(uuid.uuid4()))
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert repo.created == []


def test_the_runner_gets_one_answer_for_an_internal_tenant_and_a_missing_one(
    runner: TestClient,
) -> None:
    """A leaked runner key must not tell which tenant uids and codes are internal."""
    answers = {
        (r.status_code, r.text)
        for r in (
            runner.post("/users", json=contact(SUPER)),
            runner.post("/users", json=contact(uuid.uuid4())),
            runner.post(
                "/users", json={**contact(), "tenant_uid": None, "tenant_code": "MCKESSON"}
            ),
            runner.post("/users", json={**contact(), "tenant_uid": None, "tenant_code": "NOPE"}),
        )
    }
    assert len(answers) == 1, answers


def test_the_runner_cannot_make_an_invited_contact(runner: TestClient, repo: FakeRepo) -> None:
    """`invited` means an invitation went out: that is the invitation service's state."""
    response = runner.post("/users", json=contact(status="invited"))
    assert response.status_code == 422 and response.json()["code"] == "runner_status_refused"
    assert repo.created == []


def test_the_invitation_service_is_not_limited_like_the_runner(app: Any, repo: FakeRepo) -> None:
    client = as_caller(app, INVITATION_SERVICE)
    assert client.post("/users", json=contact(status="invited")).status_code == 201
    body = {"user_type": "internal", "email": "x@mckesson.com", "display_name": "X"}
    assert client.post("/users", json=body).status_code == 201


# ── POST /users/{uid}/tenants ────────────────────────────────────────────────────────────────


def test_the_runner_adds_a_contact_to_a_customer_tenant(runner: TestClient, repo: FakeRepo) -> None:
    uid = customer_user(repo)
    other = uuid.uuid4()
    repo.tenants[other] = tenant(other, "external", "SITE2")
    assert runner.post(f"/users/{uid}/tenants", json={"tenant_uid": str(other)}).status_code == 200
    assert repo.added == [(uid, other)]


@pytest.mark.parametrize("tenant_uid", [SUPER, PS])
def test_the_runner_cannot_add_anyone_to_an_internal_tenant(
    runner: TestClient, repo: FakeRepo, tenant_uid: uuid.UUID
) -> None:
    uid = customer_user(repo)
    response = runner.post(f"/users/{uid}/tenants", json={"tenant_uid": str(tenant_uid)})
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert repo.added == []


def test_the_runner_cannot_use_a_tenant_code_of_an_internal_tenant(
    runner: TestClient, repo: FakeRepo
) -> None:
    uid = customer_user(repo)
    response = runner.post(
        f"/users/{uid}/tenants", json={"tenant_code": "MCKESSON", "create_tenant": True}
    )
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert repo.added == []


@pytest.mark.parametrize("tenant_uid", [CUSTOMER_TENANT, SUPER, PS])
def test_the_runner_cannot_add_a_staff_user_to_any_tenant(
    runner: TestClient, repo: FakeRepo, tenant_uid: uuid.UUID
) -> None:
    uid = staff_user(repo)
    response = runner.post(f"/users/{uid}/tenants", json={"tenant_uid": str(tenant_uid)})
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert repo.added == []


def test_the_runner_gets_one_answer_for_staff_unknown_users_and_internal_tenants(
    runner: TestClient, repo: FakeRepo
) -> None:
    """A leaked runner key must not tell staff uids and internal tenants from missing ones."""
    staff, customer = staff_user(repo), customer_user(repo)
    answers = {
        (r.status_code, r.text)
        for r in (
            runner.post(f"/users/{staff}/tenants", json={"tenant_uid": str(CUSTOMER_TENANT)}),
            runner.post(
                f"/users/{uuid.uuid4()}/tenants", json={"tenant_uid": str(CUSTOMER_TENANT)}
            ),
            runner.post(f"/users/{customer}/tenants", json={"tenant_uid": str(SUPER)}),
            runner.post(f"/users/{customer}/tenants", json={"tenant_uid": str(uuid.uuid4())}),
            runner.post(f"/users/{customer}/tenants", json={"tenant_code": "NOPE"}),
        )
    }
    assert len(answers) == 1, answers
    assert repo.added == []


def test_the_runner_gets_404_for_an_unknown_user(runner: TestClient) -> None:
    response = runner.post(
        f"/users/{uuid.uuid4()}/tenants", json={"tenant_uid": str(CUSTOMER_TENANT)}
    )
    assert response.status_code == 404


def test_the_admin_and_invitation_services_can_still_add_a_user_to_any_tenant(
    app: Any, repo: FakeRepo
) -> None:
    uid = staff_user(repo)
    for caller in (BFF_INTERNAL, INVITATION_SERVICE):
        response = as_caller(app, caller).post(
            f"/users/{uid}/tenants", json={"tenant_uid": str(SUPER)}
        )
        assert response.status_code == 200, caller


# ── GET /users ───────────────────────────────────────────────────────────────────────────────


def test_the_runner_lists_users_of_one_tenant_or_by_exact_email(
    runner: TestClient, repo: FakeRepo
) -> None:
    assert runner.get("/users", params={"tenant_uid": str(CUSTOMER_TENANT)}).status_code == 200
    assert runner.get("/users", params={"email": "dr@patel.com"}).status_code == 200
    assert {c["user_type"] for c in repo.listed} == {"external"}  # never staff, whatever it asks


@pytest.mark.parametrize(
    "params",
    [{}, {"status": "active"}, {"user_type": "external"}, {"email": "  "}, {"limit": 100}],
)
def test_the_runner_cannot_list_customers_without_a_tenant_or_an_email(
    runner: TestClient, repo: FakeRepo, params: dict[str, Any]
) -> None:
    response = runner.get("/users", params=params)
    assert response.status_code == 422 and response.json()["code"] == "runner_scope_required"
    assert repo.listed == []


def test_the_runner_cannot_search_users(runner: TestClient, repo: FakeRepo) -> None:
    response = runner.get("/users", params={"tenant_uid": str(CUSTOMER_TENANT), "q": "pat"})
    assert response.status_code == 422 and response.json()["code"] == "runner_search_refused"
    assert repo.listed == []


def test_the_invitation_service_may_still_list_without_a_scope(app: Any) -> None:
    assert as_caller(app, INVITATION_SERVICE).get("/users").status_code == 200


# ── GET /role-members ────────────────────────────────────────────────────────────────────────


def test_a_customer_role_must_be_asked_per_tenant(runner: TestClient, access: FakeAccess) -> None:
    """Without tenant_uids the runner would list the contacts of every customer."""
    response = runner.get("/role-members", params={"role": "primary"})
    assert response.status_code == 422 and response.json()["code"] == "tenant_uids_required"
    assert access.asked == []
    ok = runner.get(
        "/role-members", params={"role": "primary", "tenant_uids": str(CUSTOMER_TENANT)}
    )
    assert ok.status_code == 200
    assert access.asked == [("primary", [CUSTOMER_TENANT])]


def test_a_staff_role_may_be_listed_without_tenants(runner: TestClient, access: FakeAccess) -> None:
    """Staff to pick from for a task are not tenant data: omitting tenant_uids is allowed."""
    assert runner.get("/role-members", params={"role": "reviewer"}).status_code == 200
    assert access.asked == [("reviewer", None)]


def test_an_unknown_role_without_tenants_is_empty_not_an_error(runner: TestClient) -> None:
    response = runner.get("/role-members", params={"role": "no.such"})
    assert response.status_code == 200 and response.json()["items"] == []


# ── GET /users/{uid}/access ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("caller", [WORKFLOW_RUNNER, CONFIGURATOR_SERVICE, BFF_INTERNAL])
def test_access_returns_only_the_asked_persons_permissions(
    app: Any, access: FakeAccess, caller: str
) -> None:
    uid = uuid.uuid4()
    body = as_caller(app, caller).get(f"/users/{uid}/access").json()
    assert access.asked_access == [uid]  # one person, the one asked about
    assert body == {
        "user_uid": str(uid),
        "tenant_uid": None,
        "groups": ["role.x"],
        "permissions": ["perm.y"],
    }


@pytest.mark.parametrize("caller", [WORKFLOW_RUNNER, CONFIGURATOR_SERVICE])
def test_a_store_error_is_a_503_never_an_allow(app: Any, access: FakeAccess, caller: str) -> None:
    access.fail = True
    response = as_caller(app, caller).get(f"/users/{uuid.uuid4()}/access")
    assert response.status_code == 503
    assert "permissions" not in response.json()


@pytest.mark.parametrize("error", [DBAPIError, ProgrammingError, DataError])
@pytest.mark.parametrize("caller", [WORKFLOW_RUNNER, CONFIGURATOR_SERVICE])
def test_any_database_error_is_a_503_not_a_500(
    app: Any, access: FakeAccess, caller: str, error: Any
) -> None:
    """Not only a lost connection: a statement timeout or a driver error must also be a refusal
    the callers read as 503, with the same body, never a 500 that differs from it."""
    access.error = error("select", {}, Exception("boom"))
    response = as_caller(app, caller).get(f"/users/{uuid.uuid4()}/access")
    assert response.status_code == 503 and response.json()["code"] == "store_unavailable"
