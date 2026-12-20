"""What the runner makes of the user-service's refusals: a client error is permanent (it counts as
an attempt), only an unreachable service or a 502/503/504 is an outage (it does not)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.config_client import ConfigUnavailable
from app.errors import ApiError, is_outage
from app.identity import IdentityUnavailable, UserServiceClient

TENANT = uuid.uuid4()
USER = uuid.uuid4()
EMAIL = "dr.patel@example.invalid"


def client(method: str, path: str, status: int, body: dict[str, Any]) -> UserServiceClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == (method, path)
        return httpx.Response(status, json=body, request=request)

    return UserServiceClient.from_config(
        base_url="http://user-service",
        service_token="k" * 24,
        transport=httpx.MockTransport(handler),
    )


CALLS = {
    "create_tenant": lambda c: c.create_tenant("OPP_1", "x"),
    "find_external_user": lambda c: c.find_external_user(EMAIL),
    "create_external_user": lambda c: c.create_external_user(
        TENANT, EMAIL, "x", True, "pending_approval"
    ),
    "add_user_to_tenant": lambda c: c.add_user_to_tenant(USER, TENANT),
    "tenant_has_external_user": lambda c: c.tenant_has_external_user(TENANT),
}
ROUTES = {
    "create_tenant": ("POST", "/tenants"),
    "find_external_user": ("GET", "/users"),
    "create_external_user": ("POST", "/users"),
    "add_user_to_tenant": ("POST", f"/users/{USER}/tenants"),
    "tenant_has_external_user": ("GET", "/users"),
}


@pytest.mark.parametrize(
    "name", ["create_tenant", "create_external_user", "add_user_to_tenant"]
)  # a list lookup is different: see the 404 test of the lookups below
async def test_a_404_is_a_client_error_never_an_outage(name: str) -> None:
    method, path = ROUTES[name]
    http = client(method, path, 404, {"code": "not_found"})
    with pytest.raises(ApiError) as caught:
        await CALLS[name](http)
    assert not isinstance(caught.value, IdentityUnavailable)
    assert caught.value.status_code == 404 and caught.value.code == "not_found"
    assert not is_outage(caught.value)


@pytest.mark.parametrize("name", ["find_external_user", "tenant_has_external_user"])
async def test_a_422_of_a_read_is_a_client_error_too(name: str) -> None:
    method, path = ROUTES[name]
    http = client(method, path, 422, {"code": "runner_scope_required"})
    with pytest.raises(ApiError) as caught:
        await CALLS[name](http)
    assert caught.value.status_code == 422 and not is_outage(caught.value)


@pytest.mark.parametrize(
    ("status", "outage"),
    [
        (401, False),
        (403, False),
        (500, False),
        (302, False),
        (408, True),
        (425, True),
        (429, True),
        (502, True),
        (503, True),
        (504, True),
    ],
)
async def test_only_a_down_service_is_an_outage(status: int, outage: bool) -> None:
    http = client("POST", "/tenants", status, {"code": "x"})
    with pytest.raises(IdentityUnavailable) as caught:
        await http.create_tenant("OPP_1", "x")
    assert is_outage(caught.value) is outage


async def test_a_role_that_needs_a_tenant_says_so() -> None:
    http = client("GET", "/role-members", 422, {"code": "tenant_uids_required"})
    with pytest.raises(ApiError) as caught:
        await http.role_members("primary", None)
    assert (caught.value.status_code, caught.value.code) == (
        422,
        "tenant_required_for_external_role",
    )
    assert not isinstance(caught.value, IdentityUnavailable)


async def test_another_client_error_of_role_members_is_passed_on_not_a_503() -> None:
    http = client("GET", "/role-members", 404, {"code": "not_found"})
    with pytest.raises(ApiError) as caught:
        await http.role_members("primary", [TENANT])
    assert caught.value.status_code == 404 and not is_outage(caught.value)


def test_the_configurator_outage_follows_the_same_rule() -> None:
    assert is_outage(ConfigUnavailable("x"))
    assert not is_outage(ConfigUnavailable("x", transient=False))
    assert not is_outage(IdentityUnavailable("x", transient=False))


@pytest.mark.parametrize("name", ["find_external_user", "tenant_has_external_user"])
async def test_a_404_of_a_list_lookup_is_a_route_that_is_not_there_yet_an_outage(name: str) -> None:
    """A GET of a list never says "no such tenant" with a 404: it is a deploy that is not finished,
    so it is retried, never a permanent answer about the data."""
    method, path = ROUTES[name]
    http = client(method, path, 404, {"code": "not_found"})
    with pytest.raises(IdentityUnavailable) as caught:
        await CALLS[name](http)
    assert is_outage(caught.value)


@pytest.mark.parametrize("name", ["create_tenant", "create_external_user", "add_user_to_tenant"])
@pytest.mark.parametrize("status", [408, 429])
async def test_a_mutating_call_told_to_come_back_later_is_an_outage(name: str, status: int) -> None:
    method, path = ROUTES[name]
    http = client(method, path, status, {"code": "slow_down"})
    with pytest.raises(IdentityUnavailable) as caught:
        await CALLS[name](http)
    assert is_outage(caught.value)
