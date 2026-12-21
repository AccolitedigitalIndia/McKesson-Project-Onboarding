"""Who may configure is asked of the user-service on every call, and it fails closed."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.errors import ApiError
from app.identity import IdentityUnavailable, UserServiceClient, current, use

USER = uuid.uuid4()


def _client(handler: httpx.MockTransport) -> UserServiceClient:
    return UserServiceClient.from_config(
        base_url="http://users", service_token="k" * 24, transport=handler
    )


async def test_the_permission_codes_come_from_the_access_route_with_this_services_key() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"permissions": ["configurator.access"]})

    users = _client(httpx.MockTransport(answer))
    assert await users.permission_codes(USER) == {"configurator.access"}
    assert seen[0].url.path == f"/users/{USER}/access"
    assert seen[0].headers["x-service-token"] == "k" * 24
    await users.aclose()


async def test_an_unknown_person_holds_nothing() -> None:
    users = _client(httpx.MockTransport(lambda r: httpx.Response(404)))
    assert await users.permission_codes(USER) == frozenset()
    await users.aclose()


@pytest.mark.parametrize("status", [401, 403, 500, 503])
async def test_any_other_answer_is_unavailable_never_an_allow(status: int) -> None:
    users = _client(httpx.MockTransport(lambda r: httpx.Response(status)))
    with pytest.raises(IdentityUnavailable) as caught:
        await users.permission_codes(USER)
    assert caught.value.status_code == 503
    await users.aclose()


async def test_an_unreachable_user_service_is_unavailable() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    users = _client(httpx.MockTransport(down))
    with pytest.raises(IdentityUnavailable):
        await users.permission_codes(USER)
    await users.aclose()


def test_with_no_directory_the_answer_is_unavailable() -> None:
    use(None)
    with pytest.raises(ApiError) as caught:
        current()
    assert caught.value.status_code == 503
