"""Passkey (WebAuthn factor) calls of OktaUsersApiClient against httpx.MockTransport.

The response shapes follow a real Okta org (spike 2026-12-04): the factor list is a JSON array,
a started enrolment is PENDING_ACTIVATION with creation options under _embedded.activation.
"""

from __future__ import annotations

import json

import httpx
import pytest
from okta_client import OktaError
from okta_client.response_log import endpoint_template
from okta_client.users_api import OktaUsersApiClient


def make_client(handle: httpx.MockTransport) -> OktaUsersApiClient:
    return OktaUsersApiClient(httpx.AsyncClient(base_url="https://okta.test", transport=handle))


async def test_list_returns_only_the_passkeys() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=[
                {"id": "emf1", "factorType": "email", "provider": "OKTA", "status": "ACTIVE"},
                {
                    "id": "fid1",
                    "factorType": "webauthn",
                    "status": "ACTIVE",
                    "profile": {"credentialId": "cred-1", "authenticatorName": "Phone"},
                },
                {"id": "fid2", "factorType": "webauthn", "status": "PENDING_ACTIVATION"},
            ],
        )

    factors = await make_client(httpx.MockTransport(handle)).list_webauthn_factors("00u1")

    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/v1/users/00u1/factors"
    assert [(f.id, f.status, f.credential_id) for f in factors] == [
        ("fid1", "ACTIVE", "cred-1"),
        ("fid2", "PENDING_ACTIVATION", None),
    ]


async def test_list_with_no_factors_is_empty() -> None:
    client = make_client(httpx.MockTransport(lambda _: httpx.Response(200, json=[])))
    assert await client.list_webauthn_factors("00u1") == []


async def test_start_enrolment_returns_factor_id_and_creation_options() -> None:
    seen: list[httpx.Request] = []
    options = {"challenge": "abc", "rp": {"name": "org"}, "user": {"id": "00u1"}}

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "id": "fid9",
                "factorType": "webauthn",
                "status": "PENDING_ACTIVATION",
                "_embedded": {"activation": options},
            },
        )

    enrolment = await make_client(httpx.MockTransport(handle)).start_webauthn_enrolment("00u1")

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/users/00u1/factors"
    assert json.loads(seen[0].content) == {"factorType": "webauthn", "provider": "FIDO"}
    assert enrolment.factor_id == "fid9"
    assert enrolment.creation_options == options


async def test_start_enrolment_without_options_is_an_error() -> None:
    client = make_client(
        httpx.MockTransport(lambda _: httpx.Response(200, json={"id": "fid9", "status": "X"}))
    )
    with pytest.raises(OktaError):
        await client.start_webauthn_enrolment("00u1")


async def test_activate_posts_attestation_and_client_data() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "fid9", "status": "ACTIVE"})

    await make_client(httpx.MockTransport(handle)).activate_webauthn_enrolment(
        "00u1", "fid9", attestation="att", client_data="cd"
    )

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/users/00u1/factors/fid9/lifecycle/activate"
    assert json.loads(seen[0].content) == {"attestation": "att", "clientData": "cd"}


async def test_activate_rejected_by_okta_raises() -> None:
    client = make_client(
        httpx.MockTransport(
            lambda _: httpx.Response(
                400, json={"errorCode": "E0000001", "errorSummary": "Api validation failed"}
            )
        )
    )
    with pytest.raises(OktaError) as err:
        await client.activate_webauthn_enrolment("00u1", "fid9", attestation="a", client_data="c")
    assert err.value.status_code == 400


async def test_delete_factor_sends_delete_and_accepts_204() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    await make_client(httpx.MockTransport(handle)).delete_factor("00u1", "fid1")

    assert seen[0].method == "DELETE"
    assert seen[0].url.path == "/api/v1/users/00u1/factors/fid1"


async def test_delete_is_not_repeated_after_a_server_error() -> None:
    calls = 0

    def handle(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with pytest.raises(OktaError):
        await make_client(httpx.MockTransport(handle)).delete_factor("00u1", "fid1")
    assert calls == 1  # a 5xx may have happened after Okta acted: never repeat a delete


async def test_enrolment_is_not_repeated_after_a_server_error() -> None:
    calls = 0

    def handle(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with pytest.raises(OktaError):
        await make_client(httpx.MockTransport(handle)).start_webauthn_enrolment("00u1")
    assert calls == 1


def test_factor_ids_are_not_part_of_the_logged_path() -> None:
    assert (
        endpoint_template("/api/v1/users/00u1/factors/fid1/lifecycle/activate")
        == "/api/v1/users/{id}/factors/{factor_id}/lifecycle/activate"
    )
    assert endpoint_template("/api/v1/users/00u1/factors") == "/api/v1/users/{id}/factors"
