"""Each calling service has its own key and may call only its own routes (MPL-351, Sree's review).

One shared secret used to open all trusted routes for every holder, so a copy taken from any caller
could delete a user or grant a role. Now: a key per caller (``Settings.service_tokens``), a route
names the callers it admits (``@trusted_service_for``), and anything else is a 403 with one
``access_denied`` line (``service_not_allowed``) naming the service, never the key.
"""

from __future__ import annotations

import json

import pytest
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.callers import (
    BFF_CUSTOMER,
    BFF_INTERNAL,
    CONFIGURATOR_SERVICE,
    INVITATION_SERVICE,
    KNOWN_CALLERS,
    WORKFLOW_RUNNER,
)
from app.config import MIN_TOKEN_LENGTH, Settings, get_settings
from app.main import create_app

KEYS = {
    BFF_INTERNAL: "internal-key-" + "i" * MIN_TOKEN_LENGTH,
    INVITATION_SERVICE: "invitation-key-" + "v" * MIN_TOKEN_LENGTH,
    BFF_CUSTOMER: "customer-key-" + "c" * MIN_TOKEN_LENGTH,
    WORKFLOW_RUNNER: "runner-key-" + "r" * MIN_TOKEN_LENGTH,
    CONFIGURATOR_SERVICE: "configurator-key-" + "g" * MIN_TOKEN_LENGTH,
}
UID = "00000000-0000-0000-0000-000000000001"
URL = "postgresql://u:p@localhost:1/none"


def _client() -> TestClient:
    app = create_app(Settings(database_url=URL, service_tokens=KEYS))
    return TestClient(app, raise_server_exceptions=False)


def _call(client: TestClient, caller: str, method: str, path: str) -> int:
    return client.request(
        method, path, headers={"x-service-token": KEYS[caller]}, json={}
    ).status_code


# What each service really calls (read from the callers' code), one line per route.
INVITATION_ROUTES = [
    ("GET", "/users"),
    ("POST", "/users"),
    ("PATCH", f"/users/{UID}/okta"),
    # The first invitation of a contact the onboarding recorded as pending_approval.
    ("POST", f"/users/{UID}/invite"),
    ("DELETE", f"/users/{UID}/invitation-bounce"),
    # An address that already has an account is given the tenant it is invited to (shared with
    # the admin service; removing a tenant stays the admin service's alone).
    ("POST", f"/users/{UID}/tenants"),
]
BOUNCE_ROUTES = [("POST", "/users/invitation-bounces")]
# The workflow runner makes the customer tenant and its contact, reads tenants by id, asks who
# holds a role and whether someone is staff of a tenant, reads a person's permissions, and finds the
# contacts whose invitation bounced and the tenants of one: its own routes, nothing else.
RUNNER_ROUTES = [
    ("POST", "/tenants"),
    ("GET", "/tenants"),
    ("GET", "/tenants/by-name?name=x"),
    ("GET", f"/tenants/{UID}"),
    ("POST", "/users"),
    ("GET", "/users"),
    ("POST", f"/users/{UID}/tenants"),
    ("GET", f"/users/{UID}/access"),
    ("GET", f"/users/{UID}/staff-check"),
    ("GET", "/role-members"),
    ("GET", "/users/invitation-bounces"),
    ("GET", "/users/display-names"),
    ("GET", f"/users/{UID}/membership"),
]
# The destructive ones Sree listed: the admin service only.
ADMIN_ONLY = [
    ("POST", "/auth-groups"),
    ("PUT", f"/auth-groups/{UID}/permissions"),
    ("POST", f"/auth-groups/{UID}/permissions"),
    ("POST", "/user-groups"),
    ("DELETE", f"/users/{UID}"),
    ("DELETE", f"/users/{UID}/tenants/{UID}"),
    # The inactivity report (deactivation review) is the staff app's, so the admin service only.
    ("GET", "/users/inactive"),
]
# The workflow runner's routes (POST /tenant and the primary-contact pair): the runner only.
RUNNER_ONLY = [
    ("POST", "/tenant"),
    ("PUT", f"/tenants/{UID}/primary-contact"),
    ("GET", f"/tenants/{UID}/primary-users"),
]


@pytest.mark.parametrize(("method", "path"), ADMIN_ONLY)
@pytest.mark.parametrize("caller", [INVITATION_SERVICE, BFF_CUSTOMER])
def test_the_destructive_routes_refuse_every_service_but_the_admin_one(
    caller: str, method: str, path: str
) -> None:
    client = _client()
    with capture_logs() as logs:
        assert _call(client, caller, method, path) == 403
    [denied] = [e for e in logs if e["event"] == "access_denied"]
    assert denied["reason"] == "service_not_allowed" and denied["service"] == caller
    assert KEYS[caller] not in repr(logs)  # the service's name, never its key
    # The admin service passes the interceptor (the handler then needs a database: not a 401/403).
    assert _call(client, BFF_INTERNAL, method, path) not in (401, 403)


@pytest.mark.parametrize(("method", "path"), INVITATION_ROUTES)
def test_invitation_service_reaches_its_routes_and_the_others_do_not(
    method: str, path: str
) -> None:
    client = _client()
    assert _call(client, INVITATION_SERVICE, method, path) not in (401, 403)
    assert _call(client, BFF_CUSTOMER, method, path) == 403


def test_the_admin_service_may_list_users_but_not_create_them() -> None:
    """The staff app lists staff to give roles; creating users stays the invitation service's."""
    client = _client()
    assert _call(client, BFF_INTERNAL, "GET", "/users") not in (401, 403)
    assert _call(client, BFF_INTERNAL, "POST", "/users") == 403


@pytest.mark.parametrize(("method", "path"), RUNNER_ROUTES)
def test_the_workflow_runner_reaches_its_routes(method: str, path: str) -> None:
    client = _client()
    assert _call(client, WORKFLOW_RUNNER, method, path) not in (401, 403)
    assert _call(client, BFF_CUSTOMER, method, path) == 403


def test_the_workflow_runner_reaches_nothing_else() -> None:
    client = _client()
    others = (
        ADMIN_ONLY + BOUNCE_ROUTES + [("PATCH", f"/users/{UID}/okta"), ("GET", f"/users/{UID}")]
    )
    for method, path in others:
        assert _call(client, WORKFLOW_RUNNER, method, path) == 403, path


def test_only_the_runner_reads_tenants_and_role_members() -> None:
    client = _client()
    for caller in (INVITATION_SERVICE, BFF_INTERNAL, BFF_CUSTOMER):
        for method, path in (
            ("GET", "/tenants"),
            ("GET", "/tenants/by-name?name=x"),
            ("GET", f"/tenants/{UID}"),
            ("GET", "/role-members"),
            ("GET", f"/users/{UID}/staff-check"),
        ):
            assert _call(client, caller, method, path) == 403, (caller, path)


def test_the_admin_service_still_reads_a_persons_access() -> None:
    assert _call(_client(), BFF_INTERNAL, "GET", f"/users/{UID}/access") not in (401, 403)


def test_the_other_services_cannot_make_a_tenant() -> None:
    client = _client()
    for caller in (INVITATION_SERVICE, BFF_INTERNAL, BFF_CUSTOMER):
        assert _call(client, caller, "POST", "/tenants") == 403


@pytest.mark.parametrize(("method", "path"), BOUNCE_ROUTES)
def test_bff_customer_reaches_only_the_bounce_route(method: str, path: str) -> None:
    client = _client()
    assert _call(client, BFF_CUSTOMER, method, path) not in (401, 403)
    assert _call(client, INVITATION_SERVICE, method, path) == 403
    for other_method, other_path in INVITATION_ROUTES + ADMIN_ONLY + RUNNER_ONLY:
        assert _call(client, BFF_CUSTOMER, other_method, other_path) == 403, other_path


@pytest.mark.parametrize(("method", "path"), RUNNER_ONLY)
def test_only_the_workflow_runner_reaches_the_tenant_and_primary_contact_routes(
    method: str, path: str
) -> None:
    client = _client()
    assert _call(client, WORKFLOW_RUNNER, method, path) not in (401, 403)
    for other in (BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE):
        assert _call(client, other, method, path) == 403


def test_only_the_workflow_runner_may_ask_whether_a_user_may_own_a_case() -> None:
    """The runner asks one narrow question before it gives a case to a specialist."""
    client = _client()
    path = f"/tenants/{UID}/staff/{UID}"
    assert _call(client, WORKFLOW_RUNNER, "GET", path) not in (401, 403)
    for other in (BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE):
        assert _call(client, other, "GET", path) == 403
    assert _call(client, WORKFLOW_RUNNER, "GET", "/users/inactive") == 403  # and nothing wider


def test_every_trusted_route_names_its_callers() -> None:
    """A route added with a bare ``@trusted_service`` would admit every service: refused here."""
    app = create_app(Settings(database_url=URL, service_tokens=KEYS))
    seen = 0
    for entry in _entries(app.routes):
        if entry.api is None:
            continue
        declaration = declaration_of(entry.api.endpoint)
        assert declaration is not None
        if declaration.kind != "trusted_service":
            continue
        seen += 1
        assert declaration.callers, f"{entry.api.methods} {entry.api.path} names no callers"
        assert set(declaration.callers) <= KNOWN_CALLERS, entry.api.path
    assert seen >= 30


def test_a_key_that_belongs_to_no_service_is_401_not_403() -> None:
    client = _client()
    response = client.get("/users", headers={"x-service-token": "z" * 40})
    assert response.status_code == 401


# ── the configuration ────────────────────────────────────────────────────────────────────────


def test_the_keys_are_read_from_one_json_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("USER_SERVICE_TOKENS", json.dumps(KEYS))
    assert dict(get_settings().service_tokens) == KEYS


@pytest.mark.parametrize(
    "raw",
    [None, "", "{}", "[]", "not json", json.dumps({"bff-internal": 5})],
    ids=["unset", "empty", "no keys", "a list", "not json", "key is not text"],
)
def test_the_keys_are_required_and_must_be_a_json_object(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    if raw is None:
        monkeypatch.delenv("USER_SERVICE_TOKENS", raising=False)
    else:
        monkeypatch.setenv("USER_SERVICE_TOKENS", raw)
    with pytest.raises(RuntimeError, match="USER_SERVICE_TOKENS"):
        get_settings()


def test_the_old_single_secret_alone_no_longer_starts_the_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It would be one key for everyone again: the service names what to set instead."""
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.delenv("USER_SERVICE_TOKENS", raising=False)
    monkeypatch.setenv("USER_SERVICE_TOKEN", "x" * 40)
    with pytest.raises(RuntimeError, match="USER_SERVICE_TOKENS"):
        get_settings()


@pytest.mark.parametrize(
    ("tokens", "message"),
    [
        ({}, "at least one"),
        ({"someone-else": "k" * 40}, "unknown caller"),  # a typo would lock a service out
        ({BFF_INTERNAL: "short"}, "at least"),
        ({BFF_INTERNAL: "k" * 40, BFF_CUSTOMER: "k" * 40}, "same key"),  # who is calling?
    ],
)
def test_bad_keys_cannot_build_settings(tokens: dict[str, str], message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        Settings(database_url=URL, service_tokens=tokens)


def test_the_configurator_service_reads_a_persons_access_and_nothing_else() -> None:
    """It asks what a staff member may do (for ``configurator.access``) on every call."""
    client = _client()
    assert _call(client, CONFIGURATOR_SERVICE, "GET", f"/users/{UID}/access") not in (401, 403)
    others = (
        ADMIN_ONLY
        + RUNNER_ROUTES
        + BOUNCE_ROUTES
        + [("PATCH", f"/users/{UID}/okta"), ("GET", f"/users/{UID}")]
    )
    for method, path in others:
        if (method, path) == ("GET", f"/users/{UID}/access"):
            continue
        assert _call(client, CONFIGURATOR_SERVICE, method, path) == 403, (method, path)
