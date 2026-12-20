"""The runner makes the customer tenant and its contact through the user-service's API."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from app import identity as identity_module
from app.errors import ApiError
from app.identity import (
    BATCH,
    Contact,
    IdentityUnavailable,
    TenantInfo,
    UserDirectory,
    UserExists,
    UserServiceClient,
    current,
    use,
)
from app.repository.intake import IntakeRepository

TENANT = uuid.uuid4()
USER = uuid.uuid4()
KEY = "k" * 24
EMAIL = "dr.patel@example.invalid"


class Recorder:
    """A user-service answering from a (method, path) -> response table; keeps the calls."""

    def __init__(self, answers: dict[tuple[str, str], httpx.Response | Exception]) -> None:
        self.answers = answers
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        answer = self.answers[(request.method, request.url.path)]
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(
    answers: dict[tuple[str, str], httpx.Response | Exception],
) -> tuple[UserServiceClient, Recorder]:
    recorder = Recorder(answers)
    return (
        UserServiceClient.from_config(
            base_url="http://user-service",
            service_token=KEY,
            transport=httpx.MockTransport(recorder),
        ),
        recorder,
    )


def reply(status: int, body: Any = None) -> httpx.Response:
    return httpx.Response(status, json=body if body is not None else {})


def user_body(uid: uuid.UUID = USER, tenants: tuple[uuid.UUID, ...] = (TENANT,)) -> dict[str, Any]:
    return {"uid": str(uid), "tenant_uids": [str(t) for t in tenants]}


# ---------------------------------------------------------------- the tenant
async def test_a_new_tenant_is_created_and_the_calls_carry_the_runners_key() -> None:
    http, recorder = client({("POST", "/tenants"): reply(201, {"uid": str(TENANT)})})
    assert await http.create_tenant("OPP_1", "Patel Ophthalmology") == (TENANT, True)
    [call] = recorder.calls
    assert call.headers["x-service-token"] == KEY
    assert json.loads(call.content) == {"tenant_code": "OPP_1", "name": "Patel Ophthalmology"}


async def test_a_tenant_that_exists_is_found_not_created() -> None:
    http, _ = client({("POST", "/tenants"): reply(200, {"uid": str(TENANT)})})
    assert await http.create_tenant("OPP_1", "x") == (TENANT, False)


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (409, {"code": "tenant_code_taken"}, "tenant_code_taken"),
        (422, {"code": "validation_error"}, "tenant_code_rejected"),
    ],
)
async def test_a_tenant_the_user_service_refuses_is_the_same_error_as_before(
    status: int, body: dict[str, str], code: str
) -> None:
    http, _ = client({("POST", "/tenants"): reply(status, body)})
    with pytest.raises(ApiError) as caught:
        await http.create_tenant("OPP_1", "x")
    assert (caught.value.status_code, caught.value.code) == (status, code)


@pytest.mark.parametrize("status", [401, 403, 500, 502, 503])
async def test_a_user_service_that_fails_or_refuses_the_key_is_a_503(status: int) -> None:
    http, _ = client({("POST", "/tenants"): reply(status, {"code": "x"})})
    with pytest.raises(IdentityUnavailable) as caught:
        await http.create_tenant("OPP_1", "x")
    assert (caught.value.status_code, caught.value.code) == (503, "identity_unavailable")


async def test_an_unreachable_user_service_is_a_503_that_never_names_the_address() -> None:
    http, _ = client({("POST", "/tenants"): httpx.ConnectError("no route to http://x/?e=a@b.c")})
    with pytest.raises(IdentityUnavailable) as caught:
        await http.create_tenant("OPP_1", "x")
    assert "a@b.c" not in caught.value.message


# ---------------------------------------------------------------- the contact
async def test_find_external_user_asks_for_one_external_user_by_email() -> None:
    http, recorder = client({("GET", "/users"): reply(200, {"items": [user_body()]})})
    assert await http.find_external_user(EMAIL) == Contact(USER, (TENANT,))
    params = dict(recorder.calls[0].url.params)
    assert params == {"email": EMAIL, "user_type": "external", "limit": "1"}


async def test_find_external_user_says_none_when_nobody_has_the_email() -> None:
    http, _ = client({("GET", "/users"): reply(200, {"items": []})})
    assert await http.find_external_user(EMAIL) is None


async def test_a_new_contact_is_posted_with_its_tenant_status_and_primary_flag() -> None:
    http, recorder = client({("POST", "/users"): reply(201, user_body())})
    uid = await http.create_external_user(TENANT, EMAIL, "Amit Patel", True, "pending_approval")
    assert uid == USER
    assert json.loads(recorder.calls[0].content) == {
        "user_type": "external",
        "tenant_uid": str(TENANT),
        "email": EMAIL,
        "display_name": "Amit Patel",
        "is_primary": True,
        "status": "pending_approval",
    }


async def test_a_taken_email_is_user_exists() -> None:
    http, _ = client({("POST", "/users"): reply(409, {"code": "email_conflict"})})
    with pytest.raises(UserExists):
        await http.create_external_user(TENANT, EMAIL, "x", True, "pending_approval")


async def test_a_contact_the_user_service_does_not_accept_is_a_422() -> None:
    http, _ = client({("POST", "/users"): reply(422, {"code": "tenant_mismatch"})})
    with pytest.raises(ApiError) as caught:
        await http.create_external_user(TENANT, EMAIL, "x", True, "pending_approval")
    assert (caught.value.status_code, caught.value.code) == (422, "contact_rejected")


async def test_adding_a_member_twice_is_fine() -> None:
    path = f"/users/{USER}/tenants"
    http, _ = client({("POST", path): reply(409, {"code": "already_member"})})
    await http.add_user_to_tenant(USER, TENANT)
    http, _ = client({("POST", path): reply(200, user_body())})
    await http.add_user_to_tenant(USER, TENANT)
    http, _ = client({("POST", path): reply(500)})
    with pytest.raises(IdentityUnavailable):
        await http.add_user_to_tenant(USER, TENANT)


@pytest.mark.parametrize(("items", "has"), [([user_body()], True), ([], False)])
async def test_a_tenant_has_a_contact_when_the_list_is_not_empty(
    items: list[dict[str, Any]], has: bool
) -> None:
    http, recorder = client({("GET", "/users"): reply(200, {"items": items})})
    assert await http.tenant_has_external_user(TENANT) is has
    assert dict(recorder.calls[0].url.params)["tenant_uid"] == str(TENANT)


# ---------------------------------------------------------------- the repository on top of it
class MemoryDirectory:
    """The user-service in memory: a tenant by code, one external user per email."""

    def __init__(self) -> None:
        self.tenants: dict[str, uuid.UUID] = {}
        self.users: dict[str, tuple[uuid.UUID, set[uuid.UUID]]] = {}
        self.created_with: list[tuple[bool, str]] = []
        self.race = False  # the user appears between the look and the create

    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        if code in self.tenants:
            return self.tenants[code], False
        self.tenants[code] = uuid.uuid4()
        return self.tenants[code], True

    async def find_external_user(self, email: str) -> Contact | None:
        found = self.users.get(email.lower())
        return Contact(found[0], tuple(found[1])) if found else None

    async def create_external_user(
        self, tenant_uid: uuid.UUID, email: str, display_name: str, is_primary: bool, status: str
    ) -> uuid.UUID:
        if self.race:
            self.race = False
            self.users[email.lower()] = (uuid.uuid4(), set())
            raise UserExists
        self.created_with.append((is_primary, status))
        self.users[email.lower()] = (uuid.uuid4(), {tenant_uid})
        return self.users[email.lower()][0]

    async def add_user_to_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> None:
        for uid, tenants in self.users.values():
            if uid == user_uid:
                tenants.add(tenant_uid)

    async def tenant_has_external_user(self, tenant_uid: uuid.UUID) -> bool:
        return any(tenant_uid in tenants for _, tenants in self.users.values())


def repo(directory: UserDirectory) -> IntakeRepository:
    return IntakeRepository(None, identity=directory)  # type: ignore[arg-type]


async def test_the_same_event_again_finds_the_tenant_and_the_user_it_made() -> None:
    directory = MemoryDirectory()
    intake = repo(directory)
    tenant, created = await intake.create_tenant("OPP_1", "Patel")
    assert created is True
    first = await intake.create_user(
        tenant, EMAIL, "Amit", True, "pending_approval", allow_link=True
    )
    again_tenant = await intake.create_tenant("OPP_1", "Patel")
    again_user = await intake.create_user(
        tenant, EMAIL.upper(), "Amit", True, "pending_approval", allow_link=True
    )
    assert again_tenant == (tenant, False)
    assert first[1] is True
    assert again_user == (first[0], False)
    assert directory.created_with == [(True, "pending_approval")]


async def test_a_person_who_is_already_a_user_is_added_to_the_new_tenant_not_made_again() -> None:
    directory = MemoryDirectory()
    intake = repo(directory)
    one, _ = await intake.create_tenant("OPP_1", "A")
    two, _ = await intake.create_tenant("OPP_2", "B")
    first = await intake.create_user(one, EMAIL, "Amit", True, "pending_approval", allow_link=True)
    second = await intake.create_user(two, EMAIL, "Amit", True, "pending_approval", allow_link=True)
    assert second == (first[0], False)
    assert directory.users[EMAIL][1] == {one, two}


async def test_a_user_made_by_a_call_that_got_there_first_is_used() -> None:
    directory = MemoryDirectory()
    directory.race = True
    tenant, _ = await repo(directory).create_tenant("OPP_1", "A")
    uid, created = await repo(directory).create_user(
        tenant, EMAIL, "x", True, "pending_approval", allow_link=True
    )
    assert created is False
    assert uid == directory.users[EMAIL][0]
    assert tenant in directory.users[EMAIL][1]


def test_without_a_directory_the_runner_says_the_user_service_is_missing() -> None:
    use(None)
    with pytest.raises(IdentityUnavailable):
        current()


# ---------------------------------------------------------------- what the runner reads
async def test_tenants_are_read_in_one_call_and_an_unknown_one_is_left_out() -> None:
    other, missing = uuid.uuid4(), uuid.uuid4()
    http, recorder = client(
        {
            ("GET", "/tenants"): reply(
                200,
                {
                    "items": [
                        {"uid": str(TENANT), "tenant_code": "OPP_1", "name": "Patel"},
                        {"uid": str(other), "tenant_code": "OPP_2", "name": "Shah"},
                    ]
                },
            )
        }
    )
    found = await http.tenants([TENANT, other, missing, TENANT])
    assert found == {
        TENANT: TenantInfo(TENANT, "OPP_1", "Patel"),
        other: TenantInfo(other, "OPP_2", "Shah"),
    }
    assert len(recorder.calls) == 1
    asked = recorder.calls[0].url.params["uids"].split(",")
    assert asked == [str(TENANT), str(other), str(missing)]  # once each, in order


async def test_tenants_in_a_list_longer_than_the_service_takes_go_in_several_calls() -> None:
    uids = [uuid.uuid4() for _ in range(450)]
    http, recorder = client({("GET", "/tenants"): reply(200, {"items": []})})
    assert await http.tenants(uids) == {}
    sizes = [len(r.url.params["uids"].split(",")) for r in recorder.calls]
    assert sizes == [BATCH, BATCH, BATCH, BATCH, 50]  # 100 ids: a query string of about 3.7 KB
    assert BATCH == 100


async def test_no_tenant_asks_nothing() -> None:
    http, recorder = client({})
    assert await http.tenants([]) == {}
    assert recorder.calls == []


async def test_who_holds_a_role_is_asked_for_the_tenants_allowed() -> None:
    http, recorder = client(
        {
            ("GET", "/role-members"): reply(
                200,
                {
                    "role": "mdm.specialist",
                    "items": [{"user_uid": str(USER), "display_name": "Ann"}],
                },
            )
        }
    )
    members = await http.role_members("mdm.specialist", [TENANT])
    assert [(m.user_uid, m.display_name) for m in members] == [(USER, "Ann")]
    params = recorder.calls[0].url.params
    assert params["role"] == "mdm.specialist" and params["tenant_uids"] == str(TENANT)


async def test_a_role_asked_for_every_tenant_sends_no_tenant_list_and_none_asks_nothing() -> None:
    http, recorder = client({("GET", "/role-members"): reply(200, {"items": []})})
    assert await http.role_members("mdm.specialist", None) == []
    assert "tenant_uids" not in recorder.calls[0].url.params
    assert await http.role_members("mdm.specialist", []) == []  # asked for no tenants: nobody
    assert len(recorder.calls) == 1


async def test_a_person_is_staff_of_a_tenant_as_the_service_says() -> None:
    http, recorder = client({("GET", f"/users/{USER}/staff-check"): reply(200, {"eligible": True})})
    assert await http.is_staff_of_tenant(USER, TENANT) is True
    assert recorder.calls[0].url.params["tenant_uid"] == str(TENANT)
    refused, _ = client({("GET", f"/users/{USER}/staff-check"): reply(200, {"eligible": False})})
    assert await refused.is_staff_of_tenant(USER, TENANT) is False


async def test_permissions_are_asked_on_every_call_and_never_kept() -> None:
    http, recorder = client(
        {("GET", f"/users/{USER}/access"): reply(200, {"permissions": ["queue.view_own"]})}
    )
    assert await http.permission_codes(USER) == frozenset({"queue.view_own"})
    assert await http.permission_codes(USER) == frozenset({"queue.view_own"})
    assert len(recorder.calls) == 2


async def test_a_person_the_service_does_not_know_holds_nothing() -> None:
    http, _ = client({("GET", f"/users/{USER}/access"): reply(404, {"code": "not_found"})})
    assert await http.permission_codes(USER) == frozenset()


@pytest.mark.parametrize("status", [500, 503, 401, 403])
async def test_a_service_that_cannot_answer_is_never_an_allow(status: int) -> None:
    http, _ = client({("GET", f"/users/{USER}/access"): reply(status)})
    with pytest.raises(IdentityUnavailable):
        await http.permission_codes(USER)


async def test_an_unreachable_service_is_never_an_allow_either() -> None:
    http, _ = client({("GET", f"/users/{USER}/access"): httpx.ConnectError("down")})
    with pytest.raises(IdentityUnavailable):
        await http.permission_codes(USER)


# ---------------------------------------------------------------- a disabled contact is left alone
async def test_the_status_of_a_found_contact_is_kept() -> None:
    body = {**user_body(), "status": "disabled"}
    http, _ = client({("GET", "/users"): reply(200, {"items": [body]})})
    found = await http.find_external_user(EMAIL)
    assert found is not None and found.status == "disabled"


class DisabledDirectory(MemoryDirectory):
    async def find_external_user(self, email: str) -> Contact | None:
        found = await super().find_external_user(email)
        return Contact(found.uid, found.tenant_uids, "disabled") if found else None


async def test_a_disabled_person_is_not_added_to_a_new_customer() -> None:
    directory = DisabledDirectory()
    intake = repo(directory)
    one, _ = await intake.create_tenant("OPP_1", "A")
    two, _ = await intake.create_tenant("OPP_2", "B")
    await directory.create_external_user(one, EMAIL, "Amit", True, "active")
    with pytest.raises(ApiError) as caught:
        await intake.create_user(two, EMAIL, "Amit", True, "pending_approval", allow_link=True)
    assert caught.value.status_code == 422 and caught.value.code == "contact_disabled"
    assert directory.users[EMAIL][1] == {one}, "the disabled account was left as it was"


async def test_a_disabled_person_who_already_belongs_to_the_tenant_is_not_touched_either() -> None:
    directory = DisabledDirectory()
    intake = repo(directory)
    one, _ = await intake.create_tenant("OPP_1", "A")
    uid = await directory.create_external_user(one, EMAIL, "Amit", True, "active")
    assert await intake.create_user(
        one, EMAIL, "Amit", True, "pending_approval", allow_link=True
    ) == (uid, False)


async def test_the_refusal_log_names_the_route_and_the_status_not_the_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logged: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def __getattr__(self, level: str) -> Any:
            return lambda event, **fields: logged.append((event, fields))

    monkeypatch.setattr(identity_module, "log", Recorder())
    http, _ = client({("GET", f"/users/{USER}/access"): reply(403, {"code": "forbidden"})})
    with pytest.raises(IdentityUnavailable):
        await http.permission_codes(USER)
    refused = [fields for event, fields in logged if event == "user_service_call_refused"]
    assert refused == [
        {"method": "GET", "path": "/users/{uid}/access", "status_code": 403, "code": "forbidden"}
    ]


async def test_the_contact_is_always_asked_for_by_exact_email_or_by_tenant() -> None:
    """The user-service lists users only for an exact email or a tenant: never "all"."""
    http, recorder = client({("GET", "/users"): reply(200, {"items": []})})
    await http.find_external_user(EMAIL)
    await http.tenant_has_external_user(TENANT)
    asked = [dict(c.url.params) for c in recorder.calls]
    assert "email" in asked[0] and asked[0]["user_type"] == "external"
    assert asked[1]["tenant_uid"] == str(TENANT) and asked[1]["user_type"] == "external"
