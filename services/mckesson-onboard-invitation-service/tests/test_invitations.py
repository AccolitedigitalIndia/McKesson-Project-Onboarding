"""POST /invitationService against a scripted user-service and a scripted Okta."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import structlog
from app.main import create_app
from fastapi.testclient import TestClient
from structlog.contextvars import merge_contextvars
from structlog.testing import capture_logs
from testing.helpers import SettingsFactory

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
        self.tenant_response: httpx.Response | None = None
        self.invite_response: httpx.Response | None = None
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
        if request.method == "POST" and request.url.path.endswith("/tenants"):
            if self.tenant_response is not None:
                return self.tenant_response
            wanted = json.loads(request.content).get("tenant_uid", NEW_TENANT)
            current = self.existing or user_json()
            if wanted in current["tenant_uids"]:
                return httpx.Response(409, json={"code": "already_member", "message": "x"})
            return httpx.Response(
                200, json={**current, "tenant_uids": [*current["tenant_uids"], wanted]}
            )
        if request.method == "POST" and request.url.path.endswith("/invite"):
            if self.invite_response is not None:
                return self.invite_response
            current = self.existing or user_json()
            return httpx.Response(200, json={**current, "status": "invited"})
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

    def tenant_links(self) -> list[dict[str, Any]]:
        """The body of every call that gives an existing user a tenant."""
        return [
            json.loads(c.content)
            for c in self.calls
            if c.method == "POST" and c.url.path.endswith("/tenants")
        ]

    def invites(self) -> list[str]:
        """The path of every call that moved a pending user to `invited`."""
        return [
            c.url.path for c in self.calls if c.method == "POST" and c.url.path.endswith("/invite")
        ]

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
            "display_name": "Test User",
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


def assert_no_email(env: Env) -> None:
    """Nothing was created and nothing went to Okta, so no email left."""
    assert env.users.creates() == []
    assert env.okta_calls == []


def assert_already_member(response: httpx.Response) -> None:
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "already_member"


def okta_paths(env: Env) -> list[tuple[str, str]]:
    return [(c.method, c.url.path) for c in env.okta_calls]


def test_a_contact_the_onboarding_recorded_is_invited_for_the_first_time(env: Env) -> None:
    """pending_approval is what the onboarding makes its contact: no account, no invitation yet."""
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)

    response = env.invite(tenant_uid=TENANT, is_primary=True)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert not had_account(response), "they have no account yet"
    assert len(env.users.invites()) == 1, "moved to invited through the user service"
    assert env.users.creates() == [], "the person already exists: no second user"
    assert okta_paths(env) == [
        ("POST", "/api/v1/users"),
        ("POST", "/api/v1/users/00u1/lifecycle/activate"),
    ], "Okta creates them and emails the invitation"
    assert env.okta_calls[1].url.params.get("sendEmail") == "true"


def test_a_pending_contact_is_given_the_requested_tenant_when_they_lack_it(env: Env) -> None:
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert response.status_code == 202 and not had_account(response)
    assert env.users.tenant_links() == [{"tenant_uid": NEW_TENANT}]
    assert len(env.users.invites()) == 1
    assert len(env.okta_calls) == 2


def test_a_pending_contact_is_marked_invited_before_anything_goes_to_okta(env: Env) -> None:
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)
    env.users.invite_response = httpx.Response(502, json={"code": "boom", "message": "x"})

    response = env.invite(tenant_uid=TENANT)

    assert response.status_code == 502
    assert env.okta_calls == [], "nothing is sent while the status could not be recorded"


def test_a_pending_contact_whose_tenant_is_refused_is_not_invited(env: Env) -> None:
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)
    env.users.tenant_response = httpx.Response(
        422, json={"code": "tenant_mismatch", "message": "x"}
    )

    response = env.invite(tenant_uid=NEW_TENANT)

    assert response.status_code == 422
    assert env.users.invites() == [] and env.okta_calls == []


def test_a_contact_who_signed_up_meanwhile_is_not_emailed(env: Env) -> None:
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)
    env.users.invite_response = httpx.Response(
        409, json={"code": "not_pending_approval", "message": "x"}
    )

    response = env.invite(tenant_uid=TENANT)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "already_active"
    assert env.okta_calls == []


def test_an_okta_failure_for_a_pending_contact_leaves_them_invited_for_a_resend(env: Env) -> None:
    env.users.existing = user_json(status="pending_approval", tenant=TENANT)
    env.okta["fn"] = lambda request: httpx.Response(
        503, json={"errorCode": "E0000047", "errorSummary": "rate"}
    )

    response = env.invite(tenant_uid=TENANT)

    assert response.status_code in (502, 503)
    assert len(env.users.invites()) == 1, "recorded first, as for a new address"


def test_a_repeated_invitation_after_a_failed_okta_send_delivers_instead_of_409(env: Env) -> None:
    """The failed first send left them `invited` with no Okta status: nobody was emailed."""
    env.users.existing = {
        **user_json(status="invited", tenant=TENANT),
        "addon_info": {"is_primary": False, "okta_status": None},
    }

    response = env.invite(tenant_uid=TENANT)

    assert response.status_code == 202
    assert any(path.endswith("/lifecycle/activate") for _, path in okta_paths(env))


def test_an_invited_user_with_an_okta_status_asked_for_the_same_tenant_is_still_a_409(
    env: Env,
) -> None:
    env.users.existing = {
        **user_json(status="invited", tenant=TENANT),
        "addon_info": {"is_primary": False, "okta_status": "PROVISIONED"},
    }

    assert_already_member(env.invite(tenant_uid=TENANT))

    assert env.okta_calls == []


def test_a_pending_contact_response_says_nothing_about_the_person(env: Env) -> None:
    env.users.existing = user_json(email="secret@example.com", status="pending_approval")

    body = env.invite(email="secret@example.com", tenant_uid=TENANT).text

    assert "secret@example.com" not in body and "pending_approval" not in body


def test_a_pending_user_asked_for_the_same_tenant_again_is_a_409(env: Env) -> None:
    env.users.existing = user_json(status="invited", tenant=TENANT)

    assert_already_member(env.invite(tenant_uid=TENANT))

    assert_no_email(env)


def test_a_pending_user_asked_for_another_tenant_is_given_it_without_an_email(env: Env) -> None:
    env.users.existing = user_json(status="invited", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_links() == [{"tenant_uid": NEW_TENANT}]
    assert_no_email(env)


def test_an_active_user_asked_for_a_tenant_they_have_is_a_409(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)

    assert_already_member(env.invite(tenant_uid=TENANT))

    assert_no_email(env)


def test_an_active_user_asked_for_another_tenant_is_given_it_without_an_email(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_links() == [{"tenant_uid": NEW_TENANT}]
    assert_no_email(env)


def test_a_tenant_sent_as_a_code_is_created_when_it_does_not_exist(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_code="SECOND_SITE")

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert env.users.tenant_links() == [{"tenant_code": "SECOND_SITE", "create_tenant": True}]
    assert_no_email(env)


def test_a_tenant_code_the_user_already_has_is_a_409(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)
    env.users.tenant_response = httpx.Response(409, json={"code": "already_member", "message": "x"})

    assert_already_member(env.invite(tenant_code="PATEL_OPHTHALMOLOGY"))

    assert_no_email(env)


def test_a_tenant_uid_that_is_not_a_customer_tenant_is_a_422_for_an_existing_user(
    env: Env,
) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)
    env.users.tenant_response = httpx.Response(
        422, json={"code": "tenant_not_found", "message": "x"}
    )

    assert env.invite(tenant_uid=NEW_TENANT).status_code == 422

    assert_no_email(env)


def test_a_failed_tenant_link_answers_502(env: Env) -> None:
    env.users.existing = user_json(status="active", tenant=TENANT)
    env.users.tenant_response = httpx.Response(500, json={"code": "internal_error"})

    assert env.invite(tenant_uid=NEW_TENANT).status_code == 502

    assert_no_email(env)


def test_a_disabled_user_is_left_alone(env: Env) -> None:
    env.users.existing = user_json(status="disabled", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_links() == []
    assert_no_email(env)


def test_the_body_says_nothing_about_the_person(env: Env) -> None:
    """No uid, status or tenants for a new address or an existing one; only the header differs."""
    cases: list[tuple[dict[str, Any] | None, bool]] = [
        (None, False),  # a new address
        (user_json(status="invited", tenant=TENANT), True),  # pending, another tenant
        (user_json(status="active", tenant=TENANT), True),
        (user_json(status="disabled", tenant=TENANT), True),
    ]
    answers = set()
    for existing, had in cases:
        env.users.existing = existing
        env.okta["fn"] = okta_ok()
        response = env.invite(tenant_uid=NEW_TENANT)
        answers.add((response.status_code, response.text))
        assert had_account(response) is had, existing
    assert answers == {(202, '{"status":"accepted"}')}


def test_a_request_that_loses_the_race_to_create_is_given_the_tenant(env: Env) -> None:
    # Our lookup finds nobody, our create is refused (the other request won), then they are there.
    env.users.create_response = httpx.Response(409, json={"code": "email_conflict", "message": "x"})
    env.users.appears_on_conflict = user_json(status="active", tenant=TENANT)

    response = env.invite(tenant_uid=NEW_TENANT)

    assert (response.status_code, response.json()) == (202, ACCEPTED)
    assert had_account(response)
    assert env.users.tenant_links() == [{"tenant_uid": NEW_TENANT}]
    assert env.okta_calls == []


def test_a_race_whose_winner_cannot_be_found_asks_the_caller_to_retry(env: Env) -> None:
    env.users.create_response = httpx.Response(409, json={"code": "email_conflict", "message": "x"})

    response = env.invite()

    assert response.status_code == 502  # not a "go and sign in" answer: the account is not visible
    assert env.okta_calls == []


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


def test_an_okta_that_stays_rate_limited_answers_503_after_the_retries(env: Env) -> None:
    env.okta["fn"] = okta_rate_limited_then_ok(1000)
    response = env.invite()
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "okta_rate_limited"
    assert response.json()["detail"]["retryable"] is True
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


def test_inviting_a_bounced_address_again_is_a_409_and_leaves_the_bounce(env: Env) -> None:
    env.users.existing = bounced_user_json()  # a bounced pending user is re-sent through /resend

    assert_already_member(env.invite())

    assert env.users.bounce_clears() == []
    assert env.okta_calls == []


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


# --- MPL344-D2: names Okta would refuse are refused here (422), before anything is recorded ---


def assert_nothing_ran(env: Env) -> None:
    assert env.users.calls == []
    assert env.okta_calls == []


@pytest.mark.parametrize("field", ["first_name", "last_name"])
def test_a_name_over_okta_s_50_characters_is_refused_and_nothing_runs(env: Env, field: str) -> None:
    response = env.invite(**{field: "F" * 51})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert_nothing_ran(env)


def test_a_name_of_50_characters_is_accepted(env: Env) -> None:
    assert env.invite(first_name="F" * 50, last_name="L" * 50).status_code == 202


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("first_name", "<script>alert(1)</script>"),
        ("last_name", "${7*7} ' OR 1=1 -- ../../etc/passwd"),
        ("first_name", "<b>Amit</b>"),
        ("last_name", "Patel\n"),
        ("first_name", "   "),
        ("last_name", "'-."),
    ],
)
def test_a_name_with_characters_okta_refuses_is_rejected_and_nothing_runs(
    env: Env, field: str, value: str
) -> None:
    response = env.invite(**{field: value})

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", field]
    assert "not allowed" in error["msg"] or "letter" in error["msg"]
    assert_nothing_ran(env)


@pytest.mark.parametrize(
    ("first", "last"),
    [("Amit", "Patel"), ("José", "Núñez"), ("Mary-Jane", "O'Brien"), ("Anne", "St. John, Jr.")],
)
def test_ordinary_names_are_accepted_and_sent_to_okta_as_given(
    env: Env, first: str, last: str
) -> None:
    assert env.invite(first_name=first, last_name=last).status_code == 202

    create = next(c for c in env.okta_calls if c.url.path == "/api/v1/users")
    profile = json.loads(create.content)["profile"]
    assert (profile["firstName"], profile["lastName"]) == (first, last)


def test_names_left_out_default_to_test_user_in_okta(env: Env) -> None:
    assert env.invite().status_code == 202

    create = next(c for c in env.okta_calls if c.url.path == "/api/v1/users")
    profile = json.loads(create.content)["profile"]
    assert (profile["firstName"], profile["lastName"]) == ("Test", "User")
    assert env.users.creates()[0]["display_name"] == "Test User"


def test_only_the_name_left_out_takes_the_default(env: Env) -> None:
    assert env.invite(first_name="Amit").status_code == 202

    create = next(c for c in env.okta_calls if c.url.path == "/api/v1/users")
    profile = json.loads(create.content)["profile"]
    assert (profile["firstName"], profile["lastName"]) == ("Amit", "User")


def test_an_okta_profile_validation_error_is_a_422_naming_the_causes_not_a_502(
    env: Env,
) -> None:
    def refuse_profile(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "errorCode": "E0000001",
                "errorSummary": "Api validation failed: login",
                "errorCauses": [
                    {"errorSummary": "login: Username must be in the form of an email"}
                ],
            },
        )

    env.okta["fn"] = refuse_profile

    response = env.invite()

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "okta_validation_failed"
    assert detail["retryable"] is False
    assert detail["causes"] == ["login: Username must be in the form of an email"]
    assert detail["reference"] == response.headers["x-request-id"]
    # A single call: a validation error is not retried.
    assert len(env.okta_calls) == 1


# --- each kind of Okta failure has its own status and code, and a reference to quote ---------


def okta_fails_at(path_suffix: str, status_code: int, error_code: str) -> Handler:
    """Okta works until the call whose path ends with `path_suffix`, which answers this error."""
    working = okta_ok()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(path_suffix):
            return httpx.Response(
                status_code,
                json={"errorCode": error_code, "errorSummary": "x", "errorCauses": []},
                headers={"retry-after": "0"},
            )
        return working(request)

    return handle


@pytest.mark.parametrize(
    ("path_suffix", "okta_status", "okta_code", "status", "code", "retryable"),
    [
        ("/api/v1/users", 500, "E0000009", 502, "okta_unavailable", True),
        ("/api/v1/users", 401, "E0000011", 502, "okta_misconfigured", False),
        ("/api/v1/users", 403, "E0000006", 502, "okta_misconfigured", False),
        (
            "/lifecycle/activate",
            403,
            "user_activation_failure_due_to_limit",
            503,
            "okta_user_limit_reached",
            False,
        ),
        ("/api/v1/users", 404, "E0000007", 502, "okta_request_failed", False),
    ],
)
def test_each_okta_failure_has_its_own_status_and_code(
    env: Env,
    path_suffix: str,
    okta_status: int,
    okta_code: str,
    status: int,
    code: str,
    retryable: bool,
) -> None:
    env.okta["fn"] = okta_fails_at(path_suffix, okta_status, okta_code)

    response = env.invite()

    assert response.status_code == status
    detail = response.json()["detail"]
    assert detail["code"] == code
    assert detail["retryable"] is retryable
    assert detail["message"]
    assert detail["reference"] == response.headers["x-request-id"]
    # Okta's own text never reaches the caller.
    assert "errorSummary" not in response.text and okta_code not in response.text


def test_a_server_error_on_the_activation_is_not_retryable_because_the_email_may_have_gone_out(
    env: Env,
) -> None:
    env.okta["fn"] = okta_fails_at("/lifecycle/activate", 503, "E0000009")

    response = env.invite()

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "okta_outcome_unknown"
    assert detail["retryable"] is False
    assert detail["reference"] == response.headers["x-request-id"]
    activations = [c for c in env.okta_calls if c.url.path.endswith("/lifecycle/activate")]
    assert len(activations) == 1  # never repeated


def test_a_server_error_on_a_resend_is_not_retryable_because_the_email_may_have_gone_out(
    env: Env,
) -> None:
    env.users.existing = user_json(status="invited")
    base = okta_user_exists("PROVISIONED")

    def reactivate_fails(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lifecycle/reactivate"):
            return httpx.Response(503, json={"errorCode": "E0000009", "errorSummary": "x"})
        return base(request)

    env.okta["fn"] = reactivate_fails

    response = resend(env)

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "okta_outcome_unknown"
    assert detail["retryable"] is False
    reactivations = [c for c in env.okta_calls if c.url.path.endswith("/lifecycle/reactivate")]
    assert len(reactivations) == 1


# --- the failure line: its level (MPL344-D6) and the correlation ID it keeps (MPL344-D4) ---

CORRELATION_ID = "QA-CORR-0001"


@pytest.fixture
def failure_logs(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    """The log entries of the route module, with the bound correlation ID merged in.

    The shared logging setup caches each logger on first use, which hides it from `capture_logs`
    after the first test; a fresh logger for the route module is not cached yet.
    """
    from app.routes import invitations

    monkeypatch.setattr(invitations, "log", structlog.get_logger("app.routes.invitations"))
    with capture_logs(processors=[merge_contextvars]) as logs:
        yield logs


def okta_answers(status_code: int, error_code: str, *, causes: bool = False) -> Handler:
    """Okta answers every call with this error and its own request id (no retry wait)."""
    body: dict[str, Any] = {"errorCode": error_code, "errorSummary": "x", "errorCauses": []}
    if causes:
        body["errorCauses"] = [{"errorSummary": "login: Username must be in the form of an email"}]
    return lambda _: httpx.Response(
        status_code, json=body, headers={"retry-after": "0", "x-okta-request-id": "okta-req-42"}
    )


@pytest.mark.parametrize(
    ("scenario", "expected_level", "expected_outcome"),
    [
        ("unavailable", "error", "okta_unavailable"),
        ("refused_credentials", "error", "okta_misconfigured"),
        ("forbidden", "error", "okta_misconfigured"),
        ("rate_limited", "error", "okta_rate_limited"),
        ("user_limit", "error", "okta_user_limit_reached"),
        ("validation", "warning", "okta_validation_failed"),
        ("not_found", "warning", "okta_request_failed"),
    ],
)
def test_the_final_okta_failure_line_has_the_right_level_and_keeps_the_correlation_id(
    env: Env, failure_logs: list[Any], scenario: str, expected_level: str, expected_outcome: str
) -> None:
    env.okta["fn"] = {
        "unavailable": okta_answers(500, "E0000009"),
        "refused_credentials": okta_answers(401, "E0000011"),
        "forbidden": okta_answers(403, "E0000006"),
        "rate_limited": okta_answers(429, "E0000047"),
        "user_limit": okta_fails_at(
            "/lifecycle/activate", 403, "user_activation_failure_due_to_limit"
        ),
        "validation": okta_answers(400, "E0000001", causes=True),
        "not_found": okta_answers(404, "E0000007"),
    }[scenario]

    logs = failure_logs
    response = env.client.post(
        "/invitationService",
        json={"email": "a@example.com", "tenant_uid": TENANT},
        headers={"X-Request-Id": CORRELATION_ID},
    )

    assert response.headers["x-request-id"] == CORRELATION_ID
    [line] = [entry for entry in logs if entry.get("outcome") == expected_outcome]
    assert line["log_level"] == expected_level
    # Found by the correlation ID the caller was given; Okta's id is in its own field.
    assert line["request_id"] == CORRELATION_ID
    if scenario != "user_limit":
        assert line["okta_request_id"] == "okta-req-42"
    assert "a@example.com" not in repr(logs)


def test_an_exhausted_retry_line_keeps_the_correlation_id_though_okta_sent_no_request_id(
    env: Env, failure_logs: list[Any]
) -> None:
    env.okta["fn"] = okta_rate_limited_then_ok(1000)  # 429 with no x-okta-request-id
    logs = failure_logs

    env.client.post(
        "/invitationService",
        json={"email": "a@example.com", "tenant_uid": TENANT},
        headers={"X-Request-Id": CORRELATION_ID},
    )

    [line] = [entry for entry in logs if entry.get("outcome") == "okta_rate_limited"]
    assert line["log_level"] == "error"
    assert line["request_id"] == CORRELATION_ID  # not None, not Okta's
    assert line["okta_request_id"] is None


# --- the correlation ID goes on to the user-service and to Okta (MPL344-D5) --------------------


def test_the_correlation_id_is_sent_on_to_the_user_service_and_to_okta_including_retries(
    env: Env,
) -> None:
    env.okta["fn"] = okta_rate_limited_then_ok(2)  # two 429s, then the create works

    response = env.client.post(
        "/invitationService",
        json={"email": "a@example.com", "tenant_uid": TENANT},
        headers={"X-Request-Id": CORRELATION_ID},
    )

    assert response.status_code == 202
    assert response.headers["x-request-id"] == CORRELATION_ID
    assert len(env.users.calls) >= 3  # lookup, create, record the Okta id
    assert len(env.okta_calls) >= 4  # two 429s, the create, the activation
    for call in [*env.users.calls, *env.okta_calls]:
        assert call.headers["x-request-id"] == CORRELATION_ID


def test_a_generated_correlation_id_is_the_one_sent_on(env: Env) -> None:
    response = env.invite()

    sent = {c.headers["x-request-id"] for c in [*env.users.calls, *env.okta_calls]}
    assert sent == {response.headers["x-request-id"]}


def test_recovery_state_by_okta_user_id_reads_that_user(env: Env) -> None:
    env.okta["fn"] = _okta_user("PROVISIONED")

    response = env.client.post(
        "/invitationService/recovery-state", json={"okta_user_id": "00uABC123"}
    )

    assert response.status_code == 200
    assert response.json()["status"] == "PROVISIONED"
    assert env.okta_calls[-1].url.path == "/api/v1/users/00uABC123"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"email": "a@example.com", "okta_user_id": "00uABC"},
        {"okta_user_id": "../users"},
        {"okta_user_id": ""},
    ],
)
def test_recovery_state_needs_exactly_one_valid_key(env: Env, body: dict[str, Any]) -> None:
    response = env.client.post("/invitationService/recovery-state", json=body)

    assert response.status_code == 422
    assert env.okta_calls == []


def test_reset_factors_resets_every_factor_of_that_okta_user(env: Env) -> None:
    env.okta["fn"] = lambda _: httpx.Response(200, json={})

    response = env.client.post("/invitationService/reset-factors", json={"okta_user_id": "00uABC1"})

    assert response.status_code == 204
    assert [(c.method, c.url.path) for c in env.okta_calls] == [
        ("POST", "/api/v1/users/00uABC1/lifecycle/reset_factors")
    ]


def test_reset_factors_for_an_okta_user_that_is_gone_is_404(env: Env) -> None:
    env.okta["fn"] = lambda _: httpx.Response(
        404, json={"errorCode": "E0000007", "errorSummary": "Not found"}
    )

    response = env.client.post("/invitationService/reset-factors", json={"okta_user_id": "00uGONE"})

    assert response.status_code == 404


@pytest.mark.parametrize(
    "body", [{}, {"okta_user_id": "../users"}, {"okta_user_id": "00u1", "x": 1}]
)
def test_reset_factors_needs_one_valid_okta_id(env: Env, body: dict[str, Any]) -> None:
    response = env.client.post("/invitationService/reset-factors", json=body)

    assert response.status_code == 422
    assert env.okta_calls == []


# ---------------------------------------------------------------- repeats (Idempotency-Key)
def keyed(key: str) -> dict[str, str]:
    return {"Idempotency-Key": key}


def invite_with(env: Env, key: str, email: str = "a@example.com") -> httpx.Response:
    return env.client.post(
        "/invitationService",
        json={"email": email, "tenant_uid": TENANT},
        headers=keyed(key),
    )


def resend_with(env: Env, key: str, email: str = "a@example.com") -> httpx.Response:
    return env.client.post("/invitationService/resend", json={"email": email}, headers=keyed(key))


def emails_sent(env: Env) -> int:
    """How many times Okta was asked to send the invitation email."""
    return sum(
        1
        for c in env.okta_calls
        if c.url.path.endswith(("/lifecycle/activate", "/lifecycle/reactivate"))
    )


def test_the_same_key_sends_the_first_invitation_once(env: Env) -> None:
    assert invite_with(env, "row-1").status_code == 202
    again = invite_with(env, "row-1")

    assert again.status_code == 202 and again.json() == {"status": "accepted"}
    assert not had_account(again)  # the answer the first call gave
    assert emails_sent(env) == 1
    assert len(env.users.creates()) == 1


def test_a_repeat_of_the_first_invitation_as_a_resend_sends_nothing(env: Env) -> None:
    """The review finding: the first call succeeded but its answer was lost, so the caller finds the
    contact `invited` and asks for a resend with the same key. No second email."""
    assert invite_with(env, "row-2").status_code == 202
    env.users.existing = user_json(status="invited")  # the user-service moved them to invited
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    repeated = resend_with(env, "row-2")

    assert repeated.status_code == 200
    assert emails_sent(env) == 1


def test_a_resend_repeated_with_the_same_key_sends_once(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend_with(env, "row-3").status_code == 200
    assert resend_with(env, "row-3").status_code == 200

    assert emails_sent(env) == 1


def test_a_resend_repeated_after_the_person_signed_in_is_still_a_success(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")
    assert resend_with(env, "row-4").status_code == 200
    env.users.existing = user_json(status="active")  # they used the link meanwhile

    repeated = resend_with(env, "row-4")

    assert repeated.status_code == 200  # not the 409 a new resend for an active account gets
    assert emails_sent(env) == 1


def test_another_key_is_another_send(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend_with(env, "row-5").status_code == 200
    assert resend_with(env, "row-6").status_code == 200  # a restarted step: a new row, a new key

    assert emails_sent(env) == 2


def test_without_a_key_every_call_sends(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_user_exists("PROVISIONED")

    assert resend(env).status_code == 200
    assert resend(env).status_code == 200

    assert emails_sent(env) == 2


def test_a_failed_attempt_is_not_remembered_so_the_repeat_sends(env: Env) -> None:
    env.okta["fn"] = lambda _: httpx.Response(500, json={}, headers={"retry-after": "0"})
    assert invite_with(env, "row-7").status_code == 502
    assert emails_sent(env) == 0

    env.users.existing = user_json(status="invited")  # moved to invited before Okta failed
    env.okta["fn"] = okta_user_exists("STAGED")
    repeated = resend_with(env, "row-7")  # the caller sees an invited contact: a resend

    assert repeated.status_code == 200
    assert emails_sent(env) == 1


def test_the_same_key_for_another_address_is_refused(env: Env) -> None:
    assert invite_with(env, "row-8").status_code == 202

    other = invite_with(env, "row-8", email="b@example.com")

    assert other.status_code == 422
    assert other.json()["detail"]["code"] == "idempotency_key_reused"
    assert emails_sent(env) == 1


def test_a_key_that_is_empty_or_too_long_is_refused(env: Env) -> None:
    assert invite_with(env, "").status_code == 422
    assert invite_with(env, "k" * 201).status_code == 422
    assert env.okta_calls == []


def test_a_repeat_is_logged_without_the_address_or_the_key(
    env: Env, failure_logs: list[Any]
) -> None:
    assert invite_with(env, "row-secret-9", email="private.person@example.com").status_code == 202
    failure_logs.clear()  # only the repeat

    again = invite_with(env, "row-secret-9", email="private.person@example.com")

    assert again.status_code == 202
    replayed = [e for e in failure_logs if e.get("event") == "invitation_replayed"]
    assert len(replayed) == 1 and replayed[0]["call"] == "invite"
    assert "private.person" not in str(failure_logs) and "row-secret-9" not in str(failure_logs)


# ---------------------------------------------------------------- the name on a resend
def okta_profile(env: Env) -> dict[str, Any]:
    """The profile of the Okta user a request created (the body of POST /api/v1/users)."""
    created = [c for c in env.okta_calls if c.method == "POST" and c.url.path == "/api/v1/users"]
    assert len(created) == 1
    profile: dict[str, Any] = json.loads(created[0].content)["profile"]
    return profile


def test_a_resend_that_makes_the_okta_user_again_uses_the_name_it_is_given(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_ok()  # no Okta user yet: the resend makes one

    response = env.client.post(
        "/invitationService/resend",
        json={"email": "a@example.com", "first_name": "Amit", "last_name": "Patel"},
    )

    assert response.status_code == 200
    profile = okta_profile(env)
    assert (profile["firstName"], profile["lastName"]) == ("Amit", "Patel")


def test_a_resend_without_a_name_keeps_the_placeholders(env: Env) -> None:
    env.users.existing = user_json(status="invited")
    env.okta["fn"] = okta_ok()

    assert resend(env).status_code == 200

    profile = okta_profile(env)
    assert (profile["firstName"], profile["lastName"]) == ("Test", "User")


def test_a_resend_with_a_name_okta_would_refuse_is_a_422_and_sends_nothing(env: Env) -> None:
    env.users.existing = user_json(status="invited")

    response = env.client.post(
        "/invitationService/resend", json={"email": "a@example.com", "first_name": "<b>Amit</b>"}
    )

    assert response.status_code == 422
    assert env.okta_calls == []
