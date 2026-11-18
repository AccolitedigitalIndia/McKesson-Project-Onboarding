"""OktaClient against httpx.MockTransport: exact calls and error mapping."""

from __future__ import annotations

import json

import httpx
import pytest
from app.okta.client import OktaClient, OktaError, OktaUserExistsError


def make_client(transport: httpx.MockTransport) -> OktaClient:
    return OktaClient(httpx.AsyncClient(base_url="https://okta.test", transport=transport))


async def test_create_staged_user_posts_activate_false() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    client = make_client(httpx.MockTransport(handle))
    user_id = await client.create_staged_user(email="a@b.com", first_name="A", last_name="B")

    assert user_id == "00u1"
    req = seen[0]
    assert req.method == "POST"
    assert req.url.path == "/api/v1/users"
    assert req.url.params["activate"] == "false"
    assert json.loads(req.content)["profile"] == {
        "login": "a@b.com",
        "email": "a@b.com",
        "firstName": "A",
        "lastName": "B",
    }


async def test_activate_sends_email() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"activationToken": "secret"})

    await make_client(httpx.MockTransport(handle)).activate_and_send_email("00u1")

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/users/00u1/lifecycle/activate"
    assert seen[0].url.params["sendEmail"] == "true"


async def test_existing_login_maps_to_user_exists() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "errorCode": "E0000001",
                "errorSummary": "Api validation failed: login",
                "errorCauses": [
                    {"errorSummary": "login: An object with this field already exists"}
                ],
            },
        )

    with pytest.raises(OktaUserExistsError):
        await make_client(httpx.MockTransport(handle)).create_staged_user(
            email="a@b.com", first_name="A", last_name="B"
        )


async def test_other_errors_carry_status_and_code_only() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"errorCode": "E0000011", "errorSummary": "Invalid token"})

    with pytest.raises(OktaError) as info:
        await make_client(httpx.MockTransport(handle)).activate_and_send_email("00u1")
    assert info.value.status_code == 401
    assert info.value.code == "E0000011"
    assert not isinstance(info.value, OktaUserExistsError)


async def test_network_failure_is_an_okta_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(OktaError, match="ConnectError"):
        await make_client(httpx.MockTransport(handle)).get_user("a@b.com")


async def test_get_user_encodes_login() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    user = await make_client(httpx.MockTransport(handle)).get_user("a+b@c.com")
    assert user == {"id": "00u1", "status": "STAGED"}
    assert "a%2Bb%40c.com" in str(seen[0].url)
