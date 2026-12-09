"""POST /invitationService against a scripted user-service and a scripted Okta."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from app.main import create_app
from fastapi.testclient import TestClient

from tests.conftest import SettingsFactory

TENANT = "00000000-0000-0000-0000-0000000000aa"
NEW_TENANT = "00000000-0000-0000-0000-0000000000bb"
Handler = Callable[[httpx.Request], httpx.Response]


def user_json(
    email: str = "a@example.com", status: str = "invited", tenant: str = TENANT
) -> dict[str, Any]:
    return {
        "uid": str(uuid.uuid4()),
        "user_type": "external",
        "tenant_uids": [tenant],
        "email": email,
        "display_name": "A",
        "status": status,
        "created_at": "2026-11-20T10:00:00Z",
    }


class FakeUserService:
    """Scripts the user-service: who exists, and how a create is answered."""

    def __init__(self) -> None:
        self.existing: dict[str, Any] | None = None
        self.create_response: httpx.Response | None = None
        self.okta_response: httpx.Response | None = None
        self.clear_bounce_response: httpx.Response | None = None
        self.appears_on_conflict: dict[str, Any] | None = None
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.method == "GET" and request.url.path == "/users":
            items = [self.existing] if self.existing else []
            return httpx.Response(200, json={"items": items, "total": len(items)})
        if request.method == "POST" and request.url.path == "/users":
            if self.create_response is not None:
                if self.appears_on_conflict is not None:
                    self.existing = self.appears_on_conflict  # the other request's user
                return self.create_response
            body = json.loads(request.content)
            # A tenant sent as a code is resolved by the real user-service; here it is TENANT.
            return httpx.Response(
                201, json=user_json(body["email"], body["status"], body.get("tenant_uid", TENANT))
            )
        if request.method == "PATCH" and request.url.path.endswith("/okta"):
            if self.okta_response is not None:
                return self.okta_response
            return httpx.Response(200, json=user_json())
        if request.method == "DELETE" and request.url.path.endswith("/invitation-bounce"):
            return self.clear_bounce_response or httpx.Response(204)
        return httpx.Response(404, json={"code": "not_found", "message": "x"})

    def bounce_clears(self) -> list[str]:
        return [
            c.url.path
            for c in self.calls
            if c.method == "DELETE" and c.url.path.endswith("/invitation-bounce")
        ]

    def creates(self) -> list[dict[str, Any]]:
        return [
            json.loads(c.content)
            for c in self.calls
            if c.method == "POST" and c.url.path == "/users"
        ]

    def tenant_calls(self) -> list[str]:
        """Every call that would give someone a tenant. This service never makes one."""
        return [c.url.path for c in self.calls if "/tenants" in c.url.path]

    def okta_updates(self) -> list[dict[str, Any]]:
        return [json.loads(c.content) for c in self.calls if c.method == "PATCH"]


def okta_ok(user_status: str = "STAGED") -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(("/lifecycle/activate", "/lifecycle/reactivate")):
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00u1", "status": user_status})
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    return handle


def okta_user_exists(user_status: str) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "00u1", "status": user_status})
        if request.url.path.endswith(("/lifecycle/activate", "/lifecycle/reactivate")):
            return httpx.Response(200, json={})
        return httpx.Response(
            400,
            json={
                "errorCode": "E0000001",
                "errorCauses": [{"errorSummary": "login: already exists"}],
            },
        )

    return handle


class Env:
    def __init__(
        self,
        client: TestClient,
        users: FakeUserService,
        okta_calls: list[httpx.Request],
        okta: dict[str, Handler],
    ) -> None:
        self.client, self.users, self.okta_calls, self.okta = client, users, okta_calls, okta

    def invite(self, **body: object) -> httpx.Response:
        """POST an invitation. The tenant is required, so it defaults to TENANT (by uid)."""
        if "tenant_uid" not in body and "tenant_code" not in body:
            body["tenant_uid"] = TENANT
        return self.client.post("/invitationService", json={"email": "a@example.com", **body})

    def invite_raw(self, **body: object) -> httpx.Response:
        """POST exactly this body, adding nothing."""
        return self.client.post("/invitationService", json=body)


@pytest.fixture
def env(make_settings: SettingsFactory) -> Iterator[Env]:
    users = FakeUserService()
    okta_calls: list[httpx.Request] = []
    handlers: dict[str, Handler] = {"fn": okta_ok()}

    def okta(request: httpx.Request) -> httpx.Response:
        okta_calls.append(request)
        return handlers["fn"](request)

    app = create_app(
        make_settings(),
        okta_transport=httpx.MockTransport(okta),
        user_service_transport=httpx.MockTransport(users),
    )
    with TestClient(app) as client:
        yield Env(client, users, okta_calls, handlers)


def test_invite_records_an_invited_user_through_the_user_service_then_emails(env: Env) -> None:
    response = env.invite(email="Dr.Patel@Example.com")

    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert not had_account(response)
    assert env.users.creates() == [
        {
            "user_type": "external",
            "tenant_uid": TENANT,
            "is_primary": False,
            "email": "Dr.Patel@example.com",
            "display_name": "Dr.Patel Invitee",
            "status": "invited",
        }
    ]
    assert [(c.method, c.url.path) for c in env.okta_calls] == [
        ("POST", "/api/v1/users"),
        ("POST", "/api/v1/users/00u1/lifecycle/activate"),
    ]
    assert env.okta_calls[1].url.params.get("sendEmail") == "true"


def test_the_requested_tenant_is_passed_to_the_user_service(env: Env) -> None:
    tenant = str(uuid.uuid4())
    assert env.invite(tenant_uid=tenant).status_code == 202
    assert env.users.creates()[0]["tenant_uid"] == tenant


def test_a_tenant_code_is_passed_to_the_user_service_instead_of_a_uid(env: Env) -> None:
    response = env.invite(tenant_code="PATEL_OPHTHALMOLOGY")
    assert response.status_code == 202
    sent = env.users.creates()[0]
    assert sent["tenant_code"] == "PATEL_OPHTHALMOLOGY"
    assert "tenant_uid" not in sent


def test_is_primary_defaults_to_false_and_is_passed_through(env: Env) -> None:
    assert env.invite().status_code == 202
    assert env.invite(email="b@example.com", is_primary=True).status_code == 202
    assert [c["is_primary"] for c in env.users.creates()] == [False, True]


@pytest.mark.parametrize(
    "body",
    [
        {"email": "a@example.com"},  # no tenant at all
        {"email": "a@example.com", "tenant_uid": TENANT, "tenant_code": "PATEL"},  # both
        {"email": "a@example.com", "tenant_id": TENANT},  # the old field name is not accepted
        {"email": "a@example.com", "tenant_code": "not a code"},  # malformed code
    ],
)
def test_a_request_without_exactly_one_valid_tenant_is_refused_and_nothing_runs(
    env: Env, body: dict[str, object]
) -> None:
    response = env.invite_raw(**body)
    assert response.status_code == 422
    assert env.users.calls == []
    assert env.okta_calls == []


def test_an_unknown_tenant_code_is_rejected_before_anything_is_sent_to_okta(env: Env) -> None:
    env.users.create_response = httpx.Response(
        422, json={"code": "tenant_not_found", "message": "No tenant has that tenant_code"}
    )
    response = env.invite(tenant_code="NO_SUCH_TENANT")
    assert response.status_code == 422
    assert env.okta_calls == []


def test_okta_id_and_status_are_recorded_on_the_user(env: Env) -> None:
    assert env.invite().status_code == 202
    first, second = env.users.okta_updates()
    assert first["okta_user_id"] == "00u1"
    assert first["okta_status"] == "STAGED"
    assert "okta_created_at" in first
    assert second == {"okta_status": "PROVISIONED"}


def test_a_failed_okta_details_write_before_the_email_answers_502_and_sends_no_email(
    env: Env,
) -> None:
    env.users.okta_response = httpx.Response(500, json={"code": "internal_error"})
    assert env.invite().status_code == 502
    assert [(c.method, c.url.path) for c in env.okta_calls] == [("POST", "/api/v1/users")]


def test_a_resend_to_an_invited_user_for_the_same_tenant_ignores_is_primary(env: Env) -> None:
    env.users.existing = user_json(status="invited", tenant=TENANT)
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    response = env.invite(tenant_uid=TENANT, is_primary=True)

    assert response.status_code == 202
    assert env.users.creates() == []
    assert env.users.tenant_calls() == []
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)


def test_an_invalid_tenant_is_rejected_before_anything_is_sent_to_okta(env: Env) -> None:
    env.users.create_response = httpx.Response(
        422, json={"code": "tenant_mismatch", "message": "The tenant does not exist"}
    )
    response = env.invite(tenant_uid=str(uuid.uuid4()))
    assert response.status_code == 422
    assert env.okta_calls == []


ACCEPTED = {"status": "accepted"}


def had_account(response: httpx.Response) -> bool:
    """What the calling service is told (and must not pass on): did the address have an account?"""
    return response.headers["x-address-had-account"] == "true"


def pending_user_json(okta_status: str | None, tenant: str = TENANT) -> dict[str, Any]:
    """A pending user whose Okta account is in this state (None: no Okta user yet)."""
    return {
        **user_json(status="invited", tenant=tenant),
        "addon_info": {"is_primary": False, "okta_status": okta_status},
    }


def assert_nothing_given_nothing_sent(env: Env) -> None:
    """The service neither gave the person a tenant nor sent anything to Okta."""
    assert env.users.tenant_calls() == []
    assert env.users.creates() == []
    assert env.okta_calls == []


def test_an_active_user_already_in_the_tenant_is_reported_as_existing(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_uid=TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_an_active_user_asked_for_another_tenant_is_not_given_it(env: Env) -> None:
    """Only an administrator adds a person to a tenant: this service reports the person exists."""
    env.users.existing = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_an_active_user_asked_for_a_tenant_by_code_is_not_given_it(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_code="SECOND_SITE")

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_a_non_primary_user_is_not_given_a_second_tenant_either(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)  # is_primary is not set

    response = env.invite(tenant_uid=NEW_TENANT, is_primary=False)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_a_pending_user_with_a_working_invitation_asked_for_another_tenant_is_left_alone(
    env: Env,
) -> None:
    env.users.existing = pending_user_json("PROVISIONED")  # the first email went out

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_a_pending_user_who_already_signed_in_to_okta_is_left_alone(env: Env) -> None:
    env.users.existing = pending_user_json("ACTIVE")

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


@pytest.mark.parametrize("okta_status", [None, "STAGED"])
def test_a_pending_user_who_was_never_emailed_is_sent_the_invitation(
    env: Env, okta_status: str | None
) -> None:
    # The first invite failed at Okta (no Okta user, or one created but never activated). The
    # tenant asked for does not matter: the person is unreachable until an email goes out.
    env.users.existing = pending_user_json(okta_status)
    env.okta["fn"] = okta_ok(okta_status or "STAGED")

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_calls() == []  # still no tenant given
    assert any(c.url.path.endswith("/lifecycle/activate") for c in env.okta_calls)


def test_a_pending_user_whose_first_email_bounced_is_sent_the_invitation(env: Env) -> None:
    env.users.existing = bounced_user_json()
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_calls() == []
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)
    assert env.users.bounce_clears() == [f"/users/{env.users.existing['uid']}/invitation-bounce"]


def test_a_pending_user_asked_for_again_by_tenant_code_is_sent_the_invitation(env: Env) -> None:
    # The first invite by code failed at Okta (502); the same request is retried. A code cannot be
    # compared with the user's tenants here, so a pending user is treated as the one invited.
    env.users.existing = pending_user_json("PROVISIONED")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    response = env.invite(tenant_code="PATEL_OPHTHALMOLOGY")

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)


def test_a_pending_user_retried_by_code_after_an_okta_failure_is_activated(env: Env) -> None:
    env.okta["fn"] = lambda _: httpx.Response(500, json={}, headers={"retry-after": "0"})
    assert env.invite(tenant_code="PATEL_OPHTHALMOLOGY").status_code == 502  # user stays invited

    env.users.existing = user_json(status="invited", tenant=TENANT)
    env.okta["fn"] = okta_ok()

    response = env.invite(tenant_code="PATEL_OPHTHALMOLOGY")

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert any(c.url.path.endswith("/lifecycle/activate") for c in env.okta_calls)


def test_a_disabled_user_is_left_alone_and_reported_as_existing(env: Env) -> None:
    env.users.existing = user_json(status="disabled", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert_nothing_given_nothing_sent(env)


def test_the_answer_is_the_same_for_every_kind_of_address(env: Env) -> None:
    """One outcome in the body: no uid, status or tenants, and nothing to tell a new address, a
    pending person and an active or disabled one apart. Only the calling service is told, in a
    header, whether the address had an account."""
    cases: list[tuple[dict[str, Any] | None, bool]] = [
        (None, False),  # a new address
        (user_json(status="invited", tenant=TENANT), True),  # pending: sent again
        (pending_user_json("PROVISIONED", NEW_TENANT), True),  # pending, working invitation
        (user_json(status="active", tenant=TENANT), True),
        (user_json(status="active", tenant=NEW_TENANT), True),
        (user_json(status="disabled", tenant=NEW_TENANT), True),
    ]
    answers = set()
    for existing, had in cases:
        env.users.existing = existing
        env.okta["fn"] = okta_user_exists("PROVISIONED") if existing else okta_ok()
        response = env.invite(tenant_uid=TENANT)
        answers.add((response.status_code, response.text))
        assert had_account(response) is had, existing
    assert answers == {(202, '{"status":"accepted"}')}  # one outcome for all of them


def test_a_request_that_loses_the_race_to_create_is_handled_as_an_existing_user(env: Env) -> None:
    # Our lookup finds nobody, our create is refused (the other request won), then they are there.
    env.users.create_response = httpx.Response(409, json={"code": "email_conflict", "message": "x"})
    env.users.appears_on_conflict = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_calls() == []
    assert env.okta_calls == []


def test_a_race_whose_winner_cannot_be_found_asks_the_caller_to_retry(env: Env) -> None:
    env.users.create_response = httpx.Response(409, json={"code": "email_conflict", "message": "x"})

    response = env.invite()

    assert response.status_code == 502  # not a "go and sign in" answer: the account is not visible
    assert env.okta_calls == []


def test_inviting_an_invited_address_again_resends_without_creating_another_user(
    env: Env,
) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert env.invite().status_code == 202

    assert env.users.creates() == []
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)


def test_an_okta_failure_answers_502(env: Env) -> None:
    # retry-after 0: the client retries at once, so the test does not wait
    env.okta["fn"] = lambda _: httpx.Response(500, json={}, headers={"retry-after": "0"})
    assert env.invite().status_code == 502


def okta_rate_limited_then_ok(times: int) -> Handler:
    """Okta answers 429 (retry at once) `times` times, then behaves."""
    seen = {"n": 0}
    working = okta_ok()

    def handle(request: httpx.Request) -> httpx.Response:
        if seen["n"] < times:
            seen["n"] += 1
            return httpx.Response(
                429,
                json={"errorCode": "E0000047", "errorSummary": "rate limit"},
                headers={"retry-after": "0"},
            )
        return working(request)

    return handle


def test_a_rate_limited_okta_is_retried_and_the_invitation_still_succeeds(env: Env) -> None:
    env.okta["fn"] = okta_rate_limited_then_ok(2)
    response = env.invite()
    assert response.status_code == 202
    creates = [c for c in env.okta_calls if c.method == "POST" and c.url.path == "/api/v1/users"]
    assert len(creates) == 3  # two 429s, then the create


def test_an_okta_that_stays_rate_limited_answers_502_after_the_retries(env: Env) -> None:
    env.okta["fn"] = okta_rate_limited_then_ok(1000)
    assert env.invite().status_code == 502
    assert len(env.okta_calls) == 4  # the first try and 3 retries, then it gives up
    assert not any(c.url.path.endswith("/lifecycle/activate") for c in env.okta_calls)


def test_an_address_owned_by_an_active_okta_user_is_a_conflict(env: Env) -> None:
    env.okta["fn"] = okta_user_exists("ACTIVE")
    response = env.invite()
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "already_active"
    assert response.json()["detail"]["login"] is True
    assert not any(c.url.path.endswith("/lifecycle/activate") for c in env.okta_calls)


def resend(env: Env, email: str = "a@example.com") -> httpx.Response:
    return env.client.post("/invitationService/resend", json={"email": email})


def test_resend_needs_only_the_email_and_sends_a_new_invitation(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend(env).status_code == 200

    assert env.users.creates() == []
    assert any(c.url.path.endswith("/lifecycle/reactivate") for c in env.okta_calls)


def test_resend_activates_a_staged_okta_user(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("STAGED")

    assert resend(env).status_code == 200
    assert any(c.url.path.endswith("/lifecycle/activate") for c in env.okta_calls)


def test_resend_for_an_unknown_address_is_404_and_sends_nothing(env: Env) -> None:
    assert resend(env).status_code == 404
    assert env.okta_calls == []


def test_resend_for_an_active_account_says_to_sign_in(env: Env) -> None:
    env.users.existing = user_json(status="active")
    response = resend(env)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "already_active"
    assert env.okta_calls == []


def test_resend_when_okta_user_is_already_active_says_to_sign_in(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("ACTIVE")
    response = resend(env)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "already_active"


def test_a_user_service_failure_answers_502_and_nothing_reaches_okta(env: Env) -> None:
    env.users.create_response = httpx.Response(500, json={"code": "internal_error"})
    assert env.invite().status_code == 502
    assert env.okta_calls == []


# --- A new send clears a bounced invitation (MPL-348) ----------------------------------------


def bounced_user_json() -> dict[str, Any]:
    return {
        **user_json(status="invited"),
        "addon_info": {
            "is_primary": False,
            "okta_status": "PROVISIONED",  # the email went out, then bounced
            "invitation_bounced_at": "2026-12-01T10:12:01Z",
        },
    }


def test_a_resend_clears_a_bounced_invitation_after_okta_sends_the_email(env: Env) -> None:
    env.users.existing = bounced_user_json()
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend(env).status_code == 200

    assert env.users.bounce_clears() == [f"/users/{env.users.existing['uid']}/invitation-bounce"]
    last_okta = env.okta_calls[-1].url.path
    assert last_okta.endswith("/lifecycle/reactivate")  # the email went out before the clear


def test_inviting_a_bounced_address_again_clears_the_bounce(env: Env) -> None:
    env.users.existing = bounced_user_json()
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert env.invite().status_code == 202
    assert len(env.users.bounce_clears()) == 1


def test_a_send_without_a_recorded_bounce_does_not_call_the_clear(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend(env).status_code == 200
    assert env.invite(email="new@example.com").status_code in (202, 409)
    assert env.users.bounce_clears() == []


def test_an_okta_failure_leaves_the_bounce_in_place(env: Env) -> None:
    env.users.existing = bounced_user_json()
    env.okta["fn"] = lambda _: httpx.Response(500, json={}, headers={"retry-after": "0"})

    assert resend(env).status_code == 502
    assert env.users.bounce_clears() == []


def test_a_failed_clear_is_logged_and_the_resend_still_succeeds(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    env.users.existing = bounced_user_json()
    env.users.clear_bounce_response = httpx.Response(500, json={"code": "boom", "message": "x"})
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend(env).status_code == 200
    assert "invitation_bounce_clear_failed" in caplog.text
    assert "a@example.com" not in caplog.text


# --- POST /invitationService/recovery-state ------------------------------------------------------


def _okta_user(user_status: str = "ACTIVE", password_changed: str | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": "00u1", "status": user_status, "passwordChanged": password_changed},
        )

    return handle


def test_recovery_state_returns_status_password_changed_and_sub(env: Env) -> None:
    env.okta["fn"] = _okta_user("ACTIVE", "2026-12-02T10:00:00.000Z")

    response = env.client.post("/invitationService/recovery-state", json={"email": "a@example.com"})

    assert response.status_code == 200
    assert response.json() == {
        "status": "ACTIVE",
        "password_changed": "2026-12-02T10:00:00Z",
        "sub": "00u1",
    }


def test_recovery_state_is_404_for_an_address_okta_does_not_know(env: Env) -> None:
    env.okta["fn"] = lambda request: httpx.Response(
        404, json={"errorCode": "E0000007", "errorSummary": "Not found"}
    )

    response = env.client.post("/invitationService/recovery-state", json={"email": "a@example.com"})

    assert response.status_code == 404
    assert response.json()["detail"] == "No such user"


def test_recovery_state_is_502_when_okta_fails(env: Env) -> None:
    env.okta["fn"] = lambda request: httpx.Response(401, json={"errorCode": "E0000011"})

    response = env.client.post("/invitationService/recovery-state", json={"email": "a@example.com"})

    assert response.status_code == 502


def test_recovery_state_requires_the_api_key(make_settings: SettingsFactory) -> None:
    app = create_app(
        make_settings(internal_api_key="s3cret"),
        okta_transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        user_service_transport=httpx.MockTransport(FakeUserService()),
    )
    with TestClient(app) as client:
        response = client.post("/invitationService/recovery-state", json={"email": "a@example.com"})

    assert response.status_code == 401
