"""Staff access comes from the portal's own tables, not Okta groups (needs the test database).

Staff are pre-provisioned (D5): a row an administrator created, matched by email. Signing in never
creates one. These tests sign in through the in-process session, whose identity
is only an email; the database session backend has its own tests (test_login_db.py,
test_authz_matrix.py).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import pytest
import pytest_asyncio
from app.main import app
from app.routes.admin import ADMIN_PERMISSION, get_user_service_client
from httpx import AsyncClient
from login_support import _user
from shared_api.schemas import StaffAccess, TenantRef
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.support import COOKIE, ORIGIN, WEB_ORIGIN, memory_session, settings

INTERNAL_TENANT = "00000000-0000-0000-0000-000000010000"
PS_TENANT = "00000000-0000-0000-0000-000000020000"  # Provider Solutions (migration MTIS_0001)
EMAIL = "specialist@mckesson.com"
USER_BY_EMAIL = 'SELECT uid FROM onboard."user" WHERE lower(email) = lower(:e)'
DISABLE_ALL = "UPDATE onboard.\"user\" SET status = 'disabled'"


@pytest.fixture
def sign_in(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Pretend this person has signed in (the Okta flow itself is covered in test_auth_flow)."""
    state = app.state.session_login
    monkeypatch.setattr(state, "settings", settings())

    def _sign_in(email: str = EMAIL, groups: list[str] | None = None) -> None:
        client.cookies.set(COOKIE, memory_session(state.store, email, groups=groups))

    yield _sign_in


async def provision(engine: AsyncEngine, email: str = EMAIL) -> str:
    """The row an administrator creates for a staff member: an active internal user, no role."""
    return await _user(email=email, role=None)


async def _user_uid(engine: AsyncEngine, email: str = EMAIL) -> str:
    async with engine.connect() as c:
        return str((await c.execute(text(USER_BY_EMAIL), {"e": email})).scalar_one())


async def _assign(
    engine: AsyncEngine, email: str, group: str, tenant: str = INTERNAL_TENANT
) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                'SELECT u.uid, g.uid, :t FROM onboard."user" u, onboard.auth_group g '
                "WHERE lower(u.email) = lower(:e) AND g.group_name = :g"
            ),
            {"e": email, "g": group, "t": tenant},
        )


async def test_first_sign_in_does_not_create_a_staff_user(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    """Replaces the legacy auto-create test: nobody is created by signing in (D5). A person with
    no row is refused (no_user_row) and still has no row afterwards."""
    sign_in()
    assert (await client.get("/me/access")).status_code == 403
    assert (await client.get("/api/access")).status_code == 403
    async with engine.connect() as c:
        assert (await c.execute(text('SELECT count(*) FROM onboard."user"'))).scalar_one() == 0


async def test_a_provisioned_staff_member_without_a_role_has_no_access(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    uid = await provision(engine)
    sign_in()
    r = await client.get("/me/access")
    assert r.status_code == 200
    body = r.json()
    assert body["user_uid"] == uid
    assert body["groups"] == [] and body["permissions"] == []
    async with engine.connect() as c:
        row = (
            await c.execute(
                text(
                    'SELECT u.user_type, ut.tenant_uid::text FROM onboard."user" u '
                    "JOIN onboard.user_tenant ut ON ut.user_uid = u.uid WHERE u.uid = :u"
                ),
                {"u": uid},
            )
        ).one()
    assert tuple(row) == ("internal", INTERNAL_TENANT)


async def test_the_same_person_is_found_whatever_the_email_case(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    uid = await provision(engine)
    sign_in(EMAIL)
    assert (await client.get("/me/access")).json()["user_uid"] == uid
    sign_in(EMAIL.upper())  # email case does not matter
    assert (await client.get("/me/access")).json()["user_uid"] == uid


async def test_okta_groups_in_the_token_are_ignored(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in(groups=["Admin", "onboarding:admin"])
    body = (await client.get("/me/access")).json()
    assert body["groups"] == [] and body["permissions"] == []


async def test_assigned_roles_give_their_permissions(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in()
    await _assign(engine, EMAIL, "TeamLead")
    await _assign(engine, EMAIL, "Admin")
    body = (await client.get("/me/access")).json()
    assert body["groups"] == ["Admin", "TeamLead"]
    assert body["permissions"] == ["case.assign", "case.update", "case.view", "user.manage"]


async def test_inactive_roles_and_permissions_count_for_nothing(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in()
    await _assign(engine, EMAIL, "Specialist")  # carries the inactive case.legacy
    await _assign(engine, EMAIL, "Retired")  # an inactive role
    body = (await client.get("/me/access")).json()
    assert body["groups"] == ["Specialist"]
    assert body["permissions"] == ["case.update", "case.view"]


async def test_a_role_removed_by_an_admin_stops_working_at_once(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in()
    await _assign(engine, EMAIL, "Admin")
    assert (await client.get("/me/access")).json()["permissions"]
    async with engine.begin() as c:
        await c.execute(text("DELETE FROM onboard.user_group"))
    assert (await client.get("/me/access")).json()["permissions"] == []


async def test_a_disabled_user_is_refused(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in()
    assert (await client.get("/me/access")).status_code == 200
    async with engine.begin() as c:
        await c.execute(text(DISABLE_ALL))
    assert (await client.get("/me/access")).status_code == 403


# --- the admin pass-through --------------------------------------------------------------------


@pytest_asyncio.fixture
async def upstream(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[list[httpx.Request]]:
    """A fake user-service: records what the BFF sends and answers 201."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"ok": True}, headers={"location": "/auth-groups/abc"})

    async def _client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            yield c

    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service.test")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "s" * 24)
    app.dependency_overrides[get_user_service_client] = _client
    yield seen
    app.dependency_overrides.pop(get_user_service_client, None)


async def _make_admin(engine: AsyncEngine, tenant: str = INTERNAL_TENANT) -> None:
    async with engine.begin() as c:
        await c.execute(
            text("INSERT INTO onboard.auth_permission (code) VALUES (:c) ON CONFLICT DO NOTHING"),
            {"c": ADMIN_PERMISSION},
        )
        await c.execute(
            text(
                "INSERT INTO onboard.auth_group (group_name, role_type) "
                "VALUES ('Roles admin', 'internal')"
            )
        )
        await c.execute(
            text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = 'Roles admin' AND p.code = :c"
            ),
            {"c": ADMIN_PERMISSION},
        )
    await _assign(engine, EMAIL, "Roles admin", tenant)


async def test_admin_routes_need_the_roles_manage_permission(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    await provision(engine)
    sign_in()
    assert (await client.get("/api/admin/access/auth-groups")).status_code == 403
    assert upstream == []  # nothing reached the service


async def test_an_admin_is_passed_through_with_their_uid_as_actor(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    r = await client.post(
        "/api/admin/access/auth-groups?limit=1",
        json={"group_name": "g"},
        headers={**ORIGIN, "x-actor-uid": "11111111-1111-1111-1111-111111111111"},  # not forwarded
    )
    assert r.status_code == 201 and r.json() == {"ok": True}
    assert r.headers["location"] == "/api/admin/access/auth-groups/abc"
    (sent,) = upstream
    assert sent.method == "POST" and str(sent.url) == "http://user-service.test/auth-groups?limit=1"
    assert sent.headers["x-actor-uid"] == await _user_uid(engine)
    assert sent.headers["x-service-token"] == "s" * 24


async def test_the_reason_of_a_change_reaches_the_service_in_the_body_of_a_delete(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """MPL-1184: deactivating a role, a permission or a mapping carries its reason in the body; the
    pass-through must not drop it (the service refuses a change without one)."""
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    r = await client.request(
        "DELETE",
        "/api/admin/access/auth-groups/abc/permissions/def",
        json={"reason": "too broad"},
        headers=ORIGIN,
    )
    assert r.status_code == 201
    (sent,) = upstream
    assert sent.method == "DELETE" and sent.url.path == "/auth-groups/abc/permissions/def"
    assert json.loads(sent.content) == {"reason": "too broad"}
    assert sent.headers["content-type"] == "application/json"


async def test_only_the_role_resources_can_be_reached(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    assert (await client.post("/api/admin/access/users", headers=ORIGIN)).status_code == 404
    assert (await client.delete("/api/admin/access/users", headers=ORIGIN)).status_code == 404
    assert (await client.get("/api/admin/access/health")).status_code == 404
    assert upstream == []
    uid = "22222222-2222-2222-2222-222222222222"
    assert (
        await client.get(f"/api/admin/access/users/{uid}/access")
    ).status_code == 201  # the fake's answer
    assert len(upstream) == 1


async def test_the_staff_list_is_always_internal_users_only(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    assert (await client.get("/api/admin/access/users?status=active&limit=100")).status_code == 201
    (sent,) = upstream
    assert sent.url.path == "/users"
    assert dict(sent.url.params) == {"status": "active", "limit": "100", "user_type": "internal"}
    # Asking for customers is refused, not rewritten behind the caller's back.
    assert (await client.get("/api/admin/access/users?user_type=external")).status_code == 422
    assert len(upstream) == 1


async def test_the_staff_list_passes_the_search_text_on(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """The grid's type-ahead: ``q`` (part of a name or an address) is filtered by the service."""
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    assert (await client.get("/api/admin/access/users?q=ann%20lee&limit=10")).status_code == 201
    (sent,) = upstream
    assert dict(sent.url.params) == {"q": "ann lee", "limit": "10", "user_type": "internal"}


async def test_a_repeated_query_parameter_reaches_the_service_whole(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """The staff grid asks for the roles of a whole page: ``user_uid=a&user_uid=b``."""
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    r = await client.get("/api/admin/access/user-groups?user_uid=a&user_uid=b&limit=100")
    assert r.status_code == 201
    (sent,) = upstream
    assert sent.url.params.get_list("user_uid") == ["a", "b"]


async def test_a_missing_service_url_is_503(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    monkeypatch.delenv("USER_SERVICE_URL")
    assert (await client.get("/api/admin/access/auth-groups")).status_code == 503


async def test_a_missing_service_token_is_503_and_nothing_is_sent(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    monkeypatch.delenv("USER_SERVICE_TOKEN")
    assert (await client.get("/api/admin/access/auth-groups")).status_code == 503
    assert upstream == []


async def test_the_pass_through_cannot_climb_out_of_the_role_resources(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    uid = "33333333-3333-3333-3333-333333333333"
    for path in (
        f"/api/admin/access/auth-groups/%2e%2e/users/{uid}",
        f"/api/admin/access/auth-groups%2F..%2Fusers%2F{uid}",
        "/api/admin/access/auth-groups/x%3Fa=1",
        "/api/admin/access/auth-groups//users",
        f"/api/admin/access/users/{uid}/access/extra",
        "/api/admin/access/users/not-a-uuid/access",
    ):
        r = await client.delete(path, headers=ORIGIN)
        assert r.status_code == 404, path
    assert upstream == []  # none of them reached the service


async def test_unknown_query_parameters_are_refused(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    assert (await client.get("/api/admin/access/auth-groups?evil=1")).status_code == 422
    assert (
        await client.get("/api/admin/access/auth-groups?is_active=true&limit=5")
    ).status_code == 201
    # A search text and a status belong to the staff list only: elsewhere they are refused.
    assert (await client.get("/api/admin/access/auth-groups?q=a")).status_code == 422
    assert (await client.get("/api/admin/access/user-groups?status=active")).status_code == 422


async def test_a_cookie_call_without_the_right_origin_is_refused(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """CSRF is on for every route that is not public: the resolver checks Origin on unsafe methods
    (as the customer BFF does), whatever the route's router declares."""
    await provision(engine)
    await _make_admin(engine)
    sign_in()
    body = {"group_name": "g"}

    for headers in ({}, {"origin": "https://evil.test"}):
        r = await client.post("/api/admin/access/auth-groups", json=body, headers=headers)
        assert r.status_code == 403, headers
        assert r.json()["detail"] == "Origin not allowed"
        assert r.json()["error"]["code"] == "access_denied"
        assert r.json()["error"]["reference"] == r.headers["x-request-id"]
    assert upstream == []  # nothing reached the service

    assert (
        await client.post("/api/admin/access/auth-groups", json=body, headers=ORIGIN)
    ).status_code == 201
    assert (
        await client.get("/api/admin/access/auth-groups")
    ).status_code == 201  # a GET needs no Origin
    assert (await client.get("/me/access")).status_code == 200
    assert (await client.get("/health")).status_code == 200  # a public route needs no session
    assert len(upstream) == 2
    assert WEB_ORIGIN == ORIGIN["origin"]


async def _join(engine: AsyncEngine, email: str, tenant: str) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) "
                'SELECT uid, :t FROM onboard."user" WHERE lower(email) = lower(:e)'
            ),
            {"e": email, "t": tenant},
        )


async def _leave(engine: AsyncEngine, email: str, tenant: str) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "DELETE FROM onboard.user_tenant WHERE tenant_uid = :t AND user_uid = "
                '(SELECT uid FROM onboard."user" WHERE lower(email) = lower(:e))'
            ),
            {"e": email, "t": tenant},
        )


async def test_access_lists_the_staff_members_tenants_and_the_super_flag(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    """A member of the McKesson (super) tenant is flagged; a Provider Solutions member is not."""
    await provision(engine)
    sign_in()
    me = (await client.get("/me/access")).json()
    assert me["tenants"] == [{"code": "MCKESSON", "name": "McKesson"}]
    assert me["is_super"] is True

    await _join(engine, EMAIL, PS_TENANT)
    await _leave(engine, EMAIL, INTERNAL_TENANT)
    for path in ("/me/access", "/api/access"):
        body = (await client.get(path)).json()
        assert body["tenants"] == [{"code": "PS", "name": "Provider Solutions"}], path
        assert body["is_super"] is False, path


async def test_the_access_responses_match_the_shared_models(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    """bff-internal builds these responses without importing mckesson-onboard-shared-api, so check
    them against it here: a field added on one side only fails this test (and the Zod schema mirrors
    the model)."""
    await provision(engine)
    sign_in()
    await _join(engine, EMAIL, PS_TENANT)
    body = (await client.get("/api/access")).json()
    parsed = StaffAccess.model_validate(body)
    assert set(body) == set(StaffAccess.model_fields)  # nothing extra, nothing missing
    assert {t.code for t in parsed.tenants} == {"MCKESSON", "PS"}
    me = (await client.get("/me/access")).json()
    assert [TenantRef.model_validate(t) for t in me["tenants"]] == parsed.tenants


async def test_roles_in_two_tenants_are_added_together(
    client: AsyncClient, engine: AsyncEngine, sign_in: Callable[..., None]
) -> None:
    await provision(engine)
    sign_in()
    await _join(engine, EMAIL, PS_TENANT)
    await _assign(engine, EMAIL, "TeamLead", INTERNAL_TENANT)
    await _assign(engine, EMAIL, "Admin", PS_TENANT)
    body = (await client.get("/me/access")).json()
    assert body["groups"] == ["Admin", "TeamLead"]
    assert [t["code"] for t in body["tenants"]] == ["MCKESSON", "PS"]
    assert body["is_super"] is True


async def test_only_an_admin_can_add_a_user_to_a_tenant(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """Adding a member to a tenant, the super tenant included, needs ``roles.manage``."""
    uid = "22222222-2222-2222-2222-222222222222"
    body = {"tenant_uid": INTERNAL_TENANT}
    await provision(engine)
    sign_in()
    denied = await client.post(f"/api/admin/access/users/{uid}/tenants", json=body, headers=ORIGIN)
    assert denied.status_code == 403
    assert upstream == []  # nothing reached the service

    await _make_admin(engine)
    allowed = await client.post(f"/api/admin/access/users/{uid}/tenants", json=body, headers=ORIGIN)
    assert allowed.status_code == 201  # the fake service's answer
    (sent,) = upstream
    assert (
        sent.method == "POST" and str(sent.url) == f"http://user-service.test/users/{uid}/tenants"
    )
    assert sent.headers["x-actor-uid"] == await _user_uid(engine)  # who did it, for the audit


async def _move_to_provider_solutions_only(engine: AsyncEngine) -> None:
    """Take the staff member out of the McKesson super tenant: they belong to PS alone."""
    who = 'SELECT uid FROM onboard."user" WHERE lower(email) = lower(:e)'
    async with engine.begin() as c:
        await c.execute(
            text(f"DELETE FROM onboard.user_tenant WHERE tenant_uid = :t AND user_uid IN ({who})"),
            {"t": INTERNAL_TENANT, "e": EMAIL},
        )
        await c.execute(
            text(
                f"INSERT INTO onboard.user_tenant (user_uid, tenant_uid) SELECT uid, :t "
                f'FROM onboard."user" WHERE uid IN ({who}) ON CONFLICT DO NOTHING'
            ),
            {"t": PS_TENANT, "e": EMAIL},
        )


async def test_a_super_tenant_member_without_the_permission_cannot_add_a_user_to_a_tenant(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """Being in the super tenant is visibility only (ADR-0008 D5): linking still needs the role."""
    uid = "22222222-2222-2222-2222-222222222222"
    await provision(engine)
    await _assign(engine, EMAIL, "credit.specialist")  # a real role, but not roles.manage
    sign_in()
    async with engine.connect() as c:
        in_super = await c.execute(
            text(
                'SELECT count(*) FROM onboard.user_tenant ut JOIN onboard."user" u '
                "ON u.uid = ut.user_uid WHERE lower(u.email) = lower(:e) AND ut.tenant_uid = :t"
            ),
            {"e": EMAIL, "t": INTERNAL_TENANT},
        )
        assert in_super.scalar_one() == 1  # they really are a member of the super tenant

    for tenant in (INTERNAL_TENANT, PS_TENANT):
        r = await client.post(
            f"/api/admin/access/users/{uid}/tenants", json={"tenant_uid": tenant}, headers=ORIGIN
        )
        assert r.status_code == 403, tenant
    assert upstream == []  # nothing reached the user-service


async def test_a_staff_member_outside_the_super_tenant_without_the_permission_cannot_link(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    uid = "22222222-2222-2222-2222-222222222222"
    await provision(engine)
    await _move_to_provider_solutions_only(engine)
    await _assign(engine, EMAIL, "credit.specialist", PS_TENANT)
    sign_in()
    r = await client.post(
        f"/api/admin/access/users/{uid}/tenants", json={"tenant_uid": PS_TENANT}, headers=ORIGIN
    )
    assert r.status_code == 403
    assert upstream == []


async def test_the_permission_not_the_staff_members_tenant_decides_who_may_link(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    """Recorded, not endorsed: the proxy trusts `roles.manage` alone (ADR-0008 D6, an
    administrator). It does not ask whether the administrator belongs to the tenant being given,
    so a per-tenant rule would be a change to this proxy, not to the invitation-service."""
    uid = "22222222-2222-2222-2222-222222222222"
    await provision(engine)
    await _move_to_provider_solutions_only(engine)
    await _make_admin(engine, PS_TENANT)
    sign_in()
    r = await client.post(
        f"/api/admin/access/users/{uid}/tenants",
        json={"tenant_uid": INTERNAL_TENANT},
        headers=ORIGIN,
    )
    assert r.status_code == 201  # the fake user-service's answer: the proxy let it through
    assert len(upstream) == 1


async def test_only_adding_and_removing_a_membership_can_be_reached(
    client: AsyncClient,
    engine: AsyncEngine,
    sign_in: Callable[..., None],
    upstream: list[httpx.Request],
) -> None:
    sign_in()
    await provision(engine)
    await _make_admin(engine)
    uid, tenant = "22222222-2222-2222-2222-222222222222", INTERNAL_TENANT
    assert (await client.get(f"/api/admin/access/users/{uid}/tenants")).status_code == 404
    assert (
        await client.put(f"/api/admin/access/users/{uid}/tenants", headers=ORIGIN)
    ).status_code == 404
    assert (
        await client.post(f"/api/admin/access/users/{uid}/tenants/{tenant}", headers=ORIGIN)
    ).status_code == 404
    assert (await client.get(f"/api/admin/access/users/{uid}/tenants/{tenant}")).status_code == 404
    assert upstream == []
    assert (
        await client.delete(f"/api/admin/access/users/{uid}/tenants/{tenant}", headers=ORIGIN)
    ).status_code == 201
    assert len(upstream) == 1 and upstream[0].method == "DELETE"
