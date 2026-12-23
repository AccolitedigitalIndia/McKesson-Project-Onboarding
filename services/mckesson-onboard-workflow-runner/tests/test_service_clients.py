"""The clients of case-service and user-service: shapes, error mapping, no bodies in logs."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from app.clients import CaseServiceClient, ServiceUnavailable, UserServiceClient
from app.errors import ApiError

TOKEN = "k" * 24
TENANT, CASE, USER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def make(client_cls: Any, handler: Any) -> Any:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client_cls("http://svc:8000/", TOKEN, http)


async def test_create_tenant_sends_the_key_and_reads_the_result() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"tenant_uid": str(TENANT), "created": True})

    client = make(UserServiceClient, handler)
    result = await client.create_tenant(
        tenant_code="OPP1", name="Patel", salesforce_account_id="001A"
    )
    assert (result.tenant_uid, result.created) == (TENANT, True)
    request = seen[0]
    assert (request.method, request.url.path) == ("POST", "/tenant")
    assert request.headers["x-service-token"] == TOKEN
    assert request.headers["x-actor-uid"]
    assert json.loads(request.content) == {
        "tenant_code": "OPP1",
        "name": "Patel",
        "salesforce_account_id": "001A",
    }


async def test_primary_contact_shape_and_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("PUT", f"/tenants/{TENANT}/primary-contact")
        assert json.loads(request.content) == {
            "email": "a@b.com",
            "first_name": "A",
            "current_user_uid": str(USER),
        }
        return httpx.Response(
            200, json={"user_uid": str(USER), "outcome": "unchanged", "is_primary": True}
        )

    client = make(UserServiceClient, handler)
    out = await client.primary_contact(
        TENANT, email="a@b.com", first_name="A", current_user_uid=USER
    )
    assert (out.user_uid, out.outcome, out.is_primary) == (USER, "unchanged", True)


async def test_primary_users_result() -> None:
    client = make(
        UserServiceClient,
        lambda r: httpx.Response(200, json={"user_uids": [str(USER)], "member_count": 2}),
    )
    out = await client.primary_users(TENANT)
    assert (out.user_uids, out.member_count) == ([USER], 2)


async def test_a_409_passes_through_with_its_code() -> None:
    client = make(
        UserServiceClient,
        lambda r: httpx.Response(409, json={"code": "tenant_code_taken", "message": "taken"}),
    )
    with pytest.raises(ApiError) as caught:
        await client.create_tenant(tenant_code="X1", name="n", salesforce_account_id="1")
    assert (caught.value.status_code, caught.value.code) == (409, "tenant_code_taken")


async def test_an_envelope_shaped_refusal_is_read_too() -> None:
    client = make(
        CaseServiceClient,
        lambda r: httpx.Response(
            422, json={"error": {"code": "invalid_values", "message": "no", "reference": "r"}}
        ),
    )
    with pytest.raises(ApiError) as caught:
        await client.start_workflow(CASE)
    assert (caught.value.status_code, caught.value.code) == (422, "invalid_values")


@pytest.mark.parametrize("status", [401, 403, 425, 429])
async def test_a_refusal_about_our_own_setup_is_an_outage_not_the_senders_error(
    status: int,
) -> None:
    client = make(
        CaseServiceClient, lambda r: httpx.Response(status, json={"code": "unauthorized"})
    )
    with pytest.raises(ServiceUnavailable) as caught:
        await client.init_workflow(CASE)
    # 401/403: our token or permission is wrong (configuration); 429: overloaded (connection)
    assert caught.value.misconfigured is (status in (401, 403))


async def test_a_service_that_never_finishes_is_cut_off_by_the_total_timeout() -> None:
    """A deadline for the whole call, not per phase: a service that drips bytes cannot hold the
    intake slot, the connection and the lock for ever."""
    import asyncio

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            return httpx.Response(200, json={})

    client = CaseServiceClient("http://svc:8000", TOKEN, httpx.AsyncClient(transport=Slow()))
    client.total_timeout = 0.05
    with pytest.raises(ServiceUnavailable):
        await client.init_workflow(CASE)


async def test_only_the_case_not_found_answer_means_no_case() -> None:
    missing = make(
        CaseServiceClient, lambda r: httpx.Response(404, json={"code": "case_not_found"})
    )
    assert await missing.case_by_opportunity("006-1") is None
    wrong_route = make(CaseServiceClient, lambda r: httpx.Response(404, json={"detail": "x"}))
    with pytest.raises(ServiceUnavailable) as caught:
        await wrong_route.case_by_opportunity("006-1")
    assert caught.value.misconfigured, "a route that is not there: a wrong URL"


async def test_an_opportunity_id_cannot_change_the_path() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode())
        return httpx.Response(404, json={"code": "case_not_found"})

    client = make(CaseServiceClient, handler)
    for ident in ("006/../x", "006?x=1", "006#f", "50%"):
        await client.case_by_opportunity(ident)
    assert seen == [
        "/cases/by-opportunity/006%2F..%2Fx",
        "/cases/by-opportunity/006%3Fx%3D1",
        "/cases/by-opportunity/006%23f",
        "/cases/by-opportunity/50%25",
    ]


async def test_a_5xx_a_timeout_and_no_connection_are_unavailable() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    for handler in (lambda r: httpx.Response(503), timeout, refused):
        client = make(CaseServiceClient, handler)
        with pytest.raises(ServiceUnavailable) as caught:
            await client.init_workflow(CASE)
        assert caught.value.to_api_error().status_code == 503


async def test_case_routes_and_paths() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/records/validate"):
            return httpx.Response(200, json={"problems": ["site_values_missing"]})
        if request.method == "POST" and request.url.path == "/cases":
            return httpx.Response(
                201, json={"case_uid": str(CASE), "tenant_uid": str(TENANT), "created": True}
            )
        if "by-opportunity" in request.url.path:
            return httpx.Response(404, json={"code": "case_not_found", "message": "none"})
        return httpx.Response(204)

    client = make(CaseServiceClient, handler)
    ref = await client.create_case(tenant_uid=TENANT, opportunity_id="O1", customer_type="gpo")
    assert (ref.case_uid, ref.created) == (CASE, True)
    assert await client.case_by_opportunity("O1") is None
    await client.set_primary_user(CASE, USER)
    await client.put_accounts(CASE, {"accounts": []})
    await client.put_start_values(CASE, {"values": {}})
    await client.put_identifiers(CASE, {"identifiers": {}})
    await client.put_external_refs(CASE, {"system": "salesforce", "id": "O1"})
    await client.init_workflow(CASE)
    await client.start_workflow(CASE)
    assert await client.validate_records(CASE, {}) == ["site_values_missing"]
    assert [m for m, _ in calls] == [
        "POST",
        "GET",
        "PUT",
        "PUT",
        "PUT",
        "PUT",
        "PUT",
        "POST",
        "POST",
        "POST",
    ]
    assert calls[3][1] == f"/cases/{CASE}/accounts"
    assert calls[6][1] == f"/cases/{CASE}/external-refs"


async def test_the_log_line_has_the_route_and_status_but_no_body() -> None:
    from structlog.testing import capture_logs

    client = make(
        UserServiceClient,
        lambda r: httpx.Response(201, json={"tenant_uid": str(TENANT), "created": True}),
    )
    with capture_logs() as logs:
        await client.create_tenant(
            tenant_code="OPP1", name="Secret Name", salesforce_account_id="001SECRET"
        )
    line = next(entry for entry in logs if entry["event"] == "service_call_done")
    assert line["service"] == "user-service" and line["route"] == "create_tenant"
    assert line["status_code"] == 201 and line["duration_ms"] >= 0
    assert "Secret Name" not in json.dumps(logs) and "001SECRET" not in json.dumps(logs)


async def test_set_owner_sends_the_user_and_returns_the_earlier_owner() -> None:
    earlier = uuid.uuid4()
    bodies: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("PUT", f"/cases/{CASE}/owner")
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "case_uid": str(CASE),
                "owner_user_uid": str(USER),
                "previous_owner_user_uid": str(earlier) if len(bodies) > 1 else None,
            },
        )

    client = make(CaseServiceClient, handler)
    assert await client.set_owner(CASE, USER) is None
    assert await client.set_owner(CASE, USER) == earlier
    assert bodies == [{"user_uid": str(USER)}] * 2


async def test_set_owner_passes_the_refusal_of_the_service_on() -> None:
    client = make(
        CaseServiceClient,
        lambda r: httpx.Response(422, json={"code": "owner_not_allowed", "message": "no"}),
    )
    with pytest.raises(ApiError) as exc:
        await client.set_owner(CASE, USER)
    assert (exc.value.status_code, exc.value.code) == (422, "owner_not_allowed")


async def test_staff_in_tenant_reads_the_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("GET", f"/tenants/{TENANT}/staff/{USER}")
        assert request.headers["x-service-token"] == TOKEN
        return httpx.Response(
            200,
            json={
                "user_uid": str(USER),
                "tenant_uid": str(TENANT),
                "active_internal": True,
                "member": True,
                "roles": ["onboarding.specialist"],
            },
        )

    staff = await make(UserServiceClient, handler).staff_in_tenant(TENANT, USER)
    assert staff is not None and staff.may_work and staff.roles == ["onboarding.specialist"]


async def test_staff_in_tenant_is_none_for_an_unknown_user() -> None:
    client = make(
        UserServiceClient,
        lambda r: httpx.Response(404, json={"code": "user_not_found", "message": "none"}),
    )
    assert await client.staff_in_tenant(TENANT, USER) is None


async def test_staff_in_tenant_is_an_outage_when_user_service_is_down() -> None:
    client = make(UserServiceClient, lambda r: httpx.Response(503))
    with pytest.raises(ServiceUnavailable) as caught:
        await client.staff_in_tenant(TENANT, USER)
    assert not caught.value.misconfigured
