"""``invite_user`` with the invitation service configured: the real call, against a fake service.

The service is an ``httpx.MockTransport`` that answers as the real one does (202 and the header
``X-Address-Had-Account``, or an error). Committed rows, so these use the ``world`` of ``conftest``.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
import pytest_asyncio
from workflow_engine import step2_settings as step2

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.invitation_client import InvitationClient
from itests.conftest import SYSTEM, World
from itests.test_adapters import events
from itests.test_executor import queue_row, row

pytestmark = pytest.mark.usefixtures("clean")

SENT = "okta.invitation.sent"
NAME = "Amit Patel"  # the name Step 1 recorded for the contact


@pytest_asyncio.fixture
async def contact(world: World, request: pytest.FixtureRequest) -> AsyncIterator[str]:
    """The primary contact Step 1 makes: an external user of the tenant, pending_approval unless
    the test asks for another status (``parametrize("contact", [...], indirect=True)``).
    """
    status = getattr(request, "param", "pending_approval")
    email = f"contact-{uuid.uuid4().hex[:10]}@example.com"
    async with world.engine.begin() as conn:
        user = (
            await conn.exec_driver_sql(
                'INSERT INTO onboard."user" (user_type, email, display_name, status, created_by, '
                f"updated_by) VALUES ('external', '{email}', '{NAME}', '{status}', "
                f"'{SYSTEM}', '{SYSTEM}') RETURNING uid"
            )
        ).scalar_one()
        await conn.exec_driver_sql(
            "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, is_primary, "
            f"created_by, updated_by) VALUES ('{user}', 'external', '{email}', true, "
            f"'{SYSTEM}', '{SYSTEM}')"
        )
        await conn.exec_driver_sql(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid, created_by, updated_by) "
            f"VALUES ('{user}', '{world.tenant}', '{SYSTEM}', '{SYSTEM}')"
        )
    yield email
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(f"DELETE FROM onboard.user_tenant WHERE user_uid = '{user}'")
        await conn.exec_driver_sql(f"DELETE FROM onboard.user_addon_info WHERE user_uid = '{user}'")
        await conn.exec_driver_sql(f"DELETE FROM onboard.\"user\" WHERE uid = '{user}'")


def services_for(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    mode: str = "off",
    auto_approve: bool = False,
) -> ExecutorServices:
    return ExecutorServices(
        adapters=default_adapters(mode, ServiceClients.unconnected()),
        auto_approve_invitation=auto_approve,
        invitations=InvitationClient(
            "http://invitations.test",
            "secret-key-0123456789",
            timeout_seconds=5,
            transport=httpx.MockTransport(handler),
        ),
    )


async def invite_row(world: World, case: uuid.UUID) -> uuid.UUID:
    return await queue_row(
        world, case, action_type="invite_user", payload={"what": "Invite the primary contact"}
    )


async def run(world: World, services: ExecutorServices) -> None:
    await scan_outbox(world.sessions, default_factory(), services)


def accepted(had_account: bool = False) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            202,
            json={"status": "accepted"},
            headers={"X-Address-Had-Account": str(had_account).lower()},
        )

    return handler


async def test_the_contact_is_invited_and_step_2_hears_it(world: World, contact: str) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return accepted()(request)

    await run(world, services_for(handler))
    assert (await row(world, uid))["status"] == "done"
    (request,) = seen
    assert json.loads(request.content) == {
        "email": contact,
        "tenant_uid": str(world.tenant),
        "is_primary": True,
        "first_name": "Amit",
        "last_name": "Patel",
    }
    async with world.engine.connect() as conn:
        key = (
            await conn.exec_driver_sql(
                f"SELECT idempotency_key FROM runtime.outbox_action WHERE uid = '{uid}'"
            )
        ).scalar_one()
    assert request.headers["idempotency-key"] == key, "the row's key goes with the call"
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


async def test_the_link_lifetime_setting_is_read_for_the_onboarding(world: World) -> None:
    """The sender reads ``invitation_link_lifetime`` when it sends, so a saved change applies to
    the next invitation (and the built-in default applies until something is saved)."""
    from app.repository.parameters import whole_number

    case = await world.case()
    key = "invitation_link_lifetime"
    async with world.sessions() as session:
        default = step2.DEFAULT_LINK_LIFETIME_HOURS
        assert await whole_number(session, key, case, default) == default
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO config.config_parameter (created_by, updated_by, param_key, "
            f"config_scope, value_text, unit) VALUES ('{SYSTEM}', '{SYSTEM}', '{key}', "
            "'provider', '240', 'hours')"
        )
    try:
        async with world.sessions() as session:
            assert await whole_number(session, key, case, default) == 240
    finally:
        async with world.engine.begin() as conn:
            await conn.exec_driver_sql(
                f"DELETE FROM config.config_parameter WHERE param_key = '{key}'"
            )


async def test_a_temporary_failure_is_retried_and_the_event_arrives_once(
    world: World, contact: str
) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    answers = iter(
        [httpx.Response(503, json={"detail": {"code": "okta_rate_limited", "retryable": True}})]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return next(answers, None) or accepted()(request)

    services = services_for(handler)
    await run(world, services)
    first = await row(world, uid)
    assert first["status"] == "failed" and first["retry_count"] == 1
    assert first["last_error"] == "InvitationServiceError", "the type, never the message"
    assert [e for e in await events(world, case) if e[0] == SENT] == [], "nobody is invited yet"

    async with world.engine.begin() as conn:  # the backoff has passed
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET next_attempt_at = now() - interval '1 second' "
            f"WHERE uid = '{uid}'"
        )
    await run(world, services)
    assert (await row(world, uid))["status"] == "done"
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        (422, "tenant is not an active customer tenant"),
        (409, {"code": "already_member", "message": "x"}),
        (502, {"code": "okta_misconfigured", "retryable": False}),
        (401, "bad key"),
    ],
)
async def test_a_permanent_refusal_goes_to_the_dead_letters(
    world: World, contact: str, status: int, detail: object
) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    await run(world, services_for(lambda r: httpx.Response(status, json={"detail": detail})))
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["last_error"] == "PermanentFailure"
    assert [e for e in await events(world, case) if e[0] == SENT] == [], "nobody was invited"


async def test_an_address_that_had_an_account_is_not_reported_as_invited(
    world: World, contact: str
) -> None:
    """The service linked the tenant and sent no email: Step 2 must not start its clocks."""
    case = await world.case()
    uid = await invite_row(world, case)
    await run(world, services_for(accepted(had_account=True)))
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["last_error"] == "PermanentFailure"
    assert [e for e in await events(world, case) if e[0] == SENT] == []


async def test_a_tenant_with_no_primary_contact_is_a_permanent_failure(world: World) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return accepted()(request)

    await run(world, services_for(handler))
    assert (await row(world, uid))["status"] == "dead_letter"
    assert called == [], "no call is made without a contact"


async def test_with_no_service_configured_the_invitation_is_still_the_mock(world: World) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    await run(
        world, ExecutorServices(adapters=default_adapters("off", ServiceClients.unconnected()))
    )
    assert (await row(world, uid))["status"] == "done"
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


def resend_ok(seen: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"status": "invited"})

    return handler


@pytest.mark.parametrize("contact", ["invited"], indirect=True)
async def test_a_contact_who_is_already_invited_is_sent_a_resend(
    world: World, contact: str
) -> None:
    """A retry, a resend after the link locked out, or a corrected bounce: the first invitation
    already moved the contact to invited, so a second POST would only answer already_member."""
    case = await world.case()
    uid = await invite_row(world, case)
    seen: list[httpx.Request] = []

    await run(world, services_for(resend_ok(seen)))

    assert (await row(world, uid))["status"] == "done"
    (request,) = seen
    assert request.url.path == "/invitationService/resend"
    assert json.loads(request.content) == {
        "email": contact,
        "first_name": "Amit",
        "last_name": "Patel",
    }
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


@pytest.mark.parametrize("contact", ["invited"], indirect=True)
async def test_a_resend_that_fails_for_good_is_dead_lettered(world: World, contact: str) -> None:
    case = await world.case()
    uid = await invite_row(world, case)

    await run(
        world,
        services_for(
            lambda r: httpx.Response(
                409, json={"detail": {"code": "already_active", "message": "x"}}
            )
        ),
    )

    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["last_error"] == "PermanentFailure"
    assert [e for e in await events(world, case) if e[0] == SENT] == []


@pytest.mark.parametrize("contact", ["active", "disabled"], indirect=True)
async def test_a_contact_who_cannot_be_invited_makes_no_call(world: World, contact: str) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return accepted()(request)

    await run(world, services_for(handler))

    assert (await row(world, uid))["status"] == "dead_letter"
    assert called == []
    assert [e for e in await events(world, case) if e[0] == SENT] == []


async def set_name(world: World, email: str, name: str) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE onboard.\"user\" SET display_name = '{name}' WHERE email = '{email}'"
        )


async def sent_body(world: World, case: uuid.UUID) -> dict[str, object]:
    uid = await invite_row(world, case)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return accepted()(request)

    await run(world, services_for(handler))
    assert (await row(world, uid))["status"] == "done"
    (request,) = seen
    body: dict[str, object] = json.loads(request.content)
    return body


async def test_a_contact_with_no_name_is_sent_without_one(world: World, contact: str) -> None:
    """Step 1 stores the email's local part when the event gave no name: that is not a name."""
    await set_name(world, contact, contact.split("@", 1)[0])
    body = await sent_body(world, await world.case())
    assert "first_name" not in body and "last_name" not in body


async def test_a_name_okta_would_refuse_is_left_out_and_the_invitation_still_goes(
    world: World, contact: str
) -> None:
    await set_name(world, contact, "Amit 2 Patel")  # a digit: the service would answer 422
    body = await sent_body(world, await world.case())
    assert body.get("first_name") is None and body["last_name"] == "Patel"


async def test_the_name_is_never_logged(
    world: World, contact: str, caplog: pytest.LogCaptureFixture
) -> None:
    await sent_body(world, await world.case())
    assert "Amit" not in caplog.text and "Patel" not in caplog.text


# ---------------------------------------------------- a retry of the first invitation
async def _retry_after_a_lost_answer(world: World, uid: uuid.UUID) -> None:
    """The first attempt reached the service and its answer was lost: the row is `failed` once."""
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'failed', retry_count = 1, "
            f"next_attempt_at = now() - interval '1 second' WHERE uid = '{uid}'"
        )


@pytest.mark.parametrize("contact", ["invited"], indirect=True)
async def test_a_retry_of_the_first_invitation_repeats_the_first_call_not_a_resend(
    world: World, contact: str
) -> None:
    """The contact is `invited` because the first attempt got through; a resend would email them
    again. The first call is repeated, and the service's 409 `already_member` says it went out."""
    case = await world.case()
    uid = await invite_row(world, case)
    await _retry_after_a_lost_answer(world, uid)
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(409, json={"detail": {"code": "already_member", "message": "x"}})

    await run(world, services_for(handler))

    assert paths == ["/invitationService"], "never /resend"
    assert (await row(world, uid))["status"] == "done"
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


@pytest.mark.parametrize("contact", ["invited"], indirect=True)
async def test_a_retry_of_the_first_invitation_that_never_reached_okta_is_delivered(
    world: World, contact: str
) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    await _retry_after_a_lost_answer(world, uid)
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return accepted()(request)

    await run(world, services_for(handler))

    assert paths == ["/invitationService"]
    assert (await row(world, uid))["status"] == "done"


@pytest.mark.parametrize("contact", ["invited"], indirect=True)
async def test_a_retry_of_a_resend_is_still_a_resend(world: World, contact: str) -> None:
    """An earlier invitation of the tenant is done: this row is a resend, and so is its retry."""
    case = await world.case()
    earlier = await invite_row(world, case)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE runtime.outbox_action SET status = 'done' WHERE uid = '{earlier}'"
        )
    uid = await invite_row(world, case)
    await _retry_after_a_lost_answer(world, uid)
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={})

    await run(world, services_for(handler))

    assert paths == ["/invitationService/resend"]
    assert (await row(world, uid))["status"] == "done"


# ------------------------------------------------ manual adapters and INVITATION_AUTO_APPROVE
async def invitation_tasks(world: World, case: uuid.UUID) -> list[str]:
    async with world.engine.connect() as conn:
        rows = await conn.exec_driver_sql(
            f"SELECT title FROM runtime.task WHERE onboarding_case_uid = '{case}' "
            "AND title LIKE 'Invitation:%'"
        )
        return [str(r[0]) for r in rows]


async def test_manual_adapters_raise_a_task_and_send_nothing(world: World, contact: str) -> None:
    case = await world.case()
    await invite_row(world, case)
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return accepted()(request)

    await run(world, services_for(handler, mode="manual"))
    assert called == [], "a person sends it"
    assert len(await invitation_tasks(world, case)) == 1
    assert [e for e in await events(world, case) if e[0] == SENT] == []


async def test_auto_approve_sends_the_real_invitation_without_a_task(
    world: World, contact: str
) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return accepted()(request)

    await run(world, services_for(handler, mode="manual", auto_approve=True))
    assert (await row(world, uid))["status"] == "done"
    assert len(seen) == 1 and json.loads(seen[0].content)["email"] == contact
    assert await invitation_tasks(world, case) == []
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


async def test_auto_approve_with_no_service_uses_the_mock(world: World, contact: str) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    services = ExecutorServices(
        adapters=default_adapters("manual", ServiceClients.unconnected()),
        auto_approve_invitation=True,
    )
    await run(world, services)
    assert (await row(world, uid))["status"] == "done"
    assert await invitation_tasks(world, case) == []
    assert [e for e in await events(world, case) if e[0] == SENT] == [(SENT, None)]


async def test_auto_approve_does_nothing_unless_the_adapters_are_manual(
    world: World, contact: str
) -> None:
    """The flag only skips the human task; simulated adapters never made one."""
    case = await world.case()
    uid = await invite_row(world, case)
    await run(world, services_for(accepted(), mode="simulated", auto_approve=True))
    assert (await row(world, uid))["status"] == "done"
    assert await invitation_tasks(world, case) == []
