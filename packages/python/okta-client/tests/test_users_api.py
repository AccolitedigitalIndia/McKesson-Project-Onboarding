"""OktaUsersApiClient against httpx.MockTransport: exact calls and error mapping."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from okta_client.users_api import (
    OktaError,
    OktaUserExistsError,
    OktaUsersApiClient,
    OktaValidationError,
    UserState,
)


def make_client(transport: httpx.MockTransport) -> OktaUsersApiClient:
    return OktaUsersApiClient(httpx.AsyncClient(base_url="https://okta.test", transport=transport))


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


async def test_reset_factors_posts_the_lifecycle_call() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    await make_client(httpx.MockTransport(handle)).reset_factors("00u1")

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/users/00u1/lifecycle/reset_factors"


async def test_reset_factors_maps_an_unknown_user_to_a_404_okta_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"errorCode": "E0000007", "errorSummary": "Not found"})

    with pytest.raises(OktaError) as caught:
        await make_client(httpx.MockTransport(handle)).reset_factors("00uGONE")
    assert caught.value.status_code == 404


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


async def test_get_user_state_returns_status_and_password_changed() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/users/a@b.com"
        return httpx.Response(
            200,
            json={"id": "00u1", "status": "ACTIVE", "passwordChanged": "2026-12-02T10:00:00.000Z"},
        )

    state = await make_client(httpx.MockTransport(handle)).get_user_state("a@b.com")

    assert state == UserState(
        id="00u1",
        status="ACTIVE",
        password_changed=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    )


async def test_get_user_state_password_changed_is_none_when_okta_sends_null() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED", "passwordChanged": None})

    state = await make_client(httpx.MockTransport(handle)).get_user_state("a@b.com")

    assert state.password_changed is None


async def test_get_user_state_takes_a_timestamp_without_an_offset_as_utc() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"id": "00u1", "status": "ACTIVE", "passwordChanged": "2026-12-02T10:00:00"}
        )

    state = await make_client(httpx.MockTransport(handle)).get_user_state("a@b.com")

    assert state.password_changed == datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


async def test_an_answer_without_an_id_is_an_okta_error_not_a_key_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ACTIVE"})

    with pytest.raises(OktaError):
        await make_client(httpx.MockTransport(handle)).get_user_state("a@b.com")


async def test_a_profile_validation_error_carries_the_causes() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "errorCode": "E0000001",
                "errorSummary": "Api validation failed: firstName",
                "errorCauses": [
                    {"errorSummary": "firstName: The field cannot exceed the maximum length"},
                    {"errorSummary": "lastName: Must not contain HTML"},
                ],
            },
        )

    client = make_client(httpx.MockTransport(handle))
    with pytest.raises(OktaValidationError) as caught:
        await client.create_staged_user(email="a@b.com", first_name="A", last_name="B")

    assert caught.value.status_code == 400
    assert caught.value.code == "E0000001"
    assert caught.value.causes == [
        "firstName: The field cannot exceed the maximum length",
        "lastName: Must not contain HTML",
    ]
    assert not isinstance(caught.value, OktaUserExistsError)
