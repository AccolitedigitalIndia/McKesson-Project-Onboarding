"""The client of the invitation service (``services/mckesson-onboard-invitation-service``).

``invite_user`` (Step 2) asks it to invite the onboarding's primary contact to sign in: it records
the person, creates them in Okta and Okta emails the invitation (valid 72 hours).

What the service answers (``POST /invitationService``):

* 202 and the header ``X-Address-Had-Account``: ``false`` = a new person, Okta sends the email;
  ``true`` = the address already had an account and was only given the tenant: **no email goes
  out**.
* an error whose ``detail`` is ``{"code", "message", "retryable", "reference"}`` (Okta failures)
  or a plain string (validation, the user service): 422 refused, 409 already a member or signed up,
  502 / 503 Okta or the user service failed. 401 / 403: the key is wrong.

A contact the onboarding recorded (``pending_approval``) is invited with
``POST /invitationService``: the service moves them to ``invited`` and Okta emails them. Every
later email to that contact (a retry, a resend after the link locked out, a corrected bounce) is
``POST /invitationService/resend`` (200 and the person; 404 no such pending person; 409
``already_active``): a second POST would only answer ``already_member``.

This client turns the answer into an ``InviteResult`` or an ``InvitationServiceError`` that says
whether trying again can help (``retryable``). It never logs or raises the email, the request or the
response body: only ids, the status, the error code and the duration (ADR-0005).

The row's key is sent as ``Idempotency-Key`` on both calls. The invitation service remembers a key
once its email has gone out and answers a repeat of it without emailing again (24 hours, bound to
the address; ``app/idempotency.py`` there). That memory is **in the service's process**: a restart
or another replica forgets it. So the runner does not depend on it for a retry of the first
invitation (``executor/senders/invite.py`` repeats the first call, which the service answers from
the contact's stored state), but a repeated resend is protected only by it until it moves to a
store the replicas share.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from mckesson_logging import get_logger

log = get_logger(__name__)

INVITATION_PATH = "/invitationService"
RESEND_PATH = "/invitationService/resend"
HAD_ACCOUNT_HEADER = "x-address-had-account"
# What the invitation service answers (409) to a first invitation for an address that is already a
# member of the tenant and invited: the sender treats it as sent when it repeats its first call.
ALREADY_MEMBER = "already_member"
# Status codes that mean "try again" whatever the body says (the body may refine a 502 / 503).
_RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


class InvitationServiceError(Exception):
    """The invitation service did not invite the contact.

    ``code`` is a short machine word (never a value from the request or the response body).
    ``retryable`` says whether the same request can succeed later: the executor retries a
    retryable one with backoff, and sends a permanent one to the dead letters.
    """

    def __init__(self, code: str, *, retryable: bool, status_code: int | None = None) -> None:
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        super().__init__(code)


@dataclass(frozen=True)
class InviteResult:
    """The invitation service accepted the request."""

    # True: the address already had an account and no email was sent.
    had_account: bool


class InvitationClient:
    """Calls the invitation service. One per process; ``aclose`` it at shutdown."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )
        self._api_key = api_key

    async def aclose(self) -> None:
        await self._client.aclose()

    async def invite(
        self,
        *,
        email: str,
        tenant_uid: uuid.UUID,
        idempotency_key: str,
        is_primary: bool = True,
        first_name: str | None = None,
        last_name: str | None = None,
    ) -> InviteResult:
        """The first invitation of a ``pending_approval`` contact. The names (personal data: in
        the body only, never logged) are what Okta shows; left out, the service uses placeholders.

        Raises ``InvitationServiceError``.
        """
        return await self._call(
            INVITATION_PATH,
            {
                "email": email,
                "tenant_uid": str(tenant_uid),
                "is_primary": is_primary,
                **_names(first_name, last_name),
            },
            idempotency_key,
            tenant_uid,
            ok_status=httpx.codes.ACCEPTED,
        )

    async def resend(
        self,
        *,
        email: str,
        tenant_uid: uuid.UUID,
        idempotency_key: str,
        first_name: str | None = None,
        last_name: str | None = None,
    ) -> InviteResult:
        """Another invitation email for a contact who is already ``invited``. The names are used
        only if the service has to make the Okta user again.

        ``tenant_uid`` is only for the log. Raises ``InvitationServiceError``.
        """
        return await self._call(
            RESEND_PATH,
            {"email": email, **_names(first_name, last_name)},
            idempotency_key,
            tenant_uid,
            ok_status=httpx.codes.OK,
        )

    async def _call(
        self,
        path: str,
        body: dict[str, Any],
        idempotency_key: str,
        tenant_uid: uuid.UUID,
        *,
        ok_status: int,
    ) -> InviteResult:
        started = time.monotonic()
        try:
            response = await self._client.post(
                path,
                json=body,
                headers={"X-API-Key": self._api_key, "Idempotency-Key": idempotency_key},
            )
        except httpx.TimeoutException:
            raise self._failed("timeout", True, None, started) from None
        except httpx.TransportError:
            # The service could not be reached. The request may or may not have arrived: asking
            # again is safe (the service resumes by email).
            raise self._failed("unreachable", True, None, started) from None

        duration_ms = round((time.monotonic() - started) * 1000, 1)
        if response.status_code == ok_status:
            # Only the first invitation says whether the address already had an account (and then
            # no email goes out). A resend always sends one.
            had_account = (
                path == INVITATION_PATH
                and response.headers.get(HAD_ACCOUNT_HEADER, "").strip().lower() == "true"
            )
            log.info(
                "invitation_service_called",
                category="integration",
                outcome="success",
                target_system="invitation_service",
                result="accepted",
                call="invite" if path == INVITATION_PATH else "resend",
                status_code=response.status_code,
                had_account=had_account,
                tenant_uid=str(tenant_uid),
                duration_ms=duration_ms,
            )
            return InviteResult(had_account=had_account)
        code, retryable = _classify(response)
        raise self._failed(code, retryable, response.status_code, started, tenant_uid)

    def _failed(
        self,
        code: str,
        retryable: bool,
        status_code: int | None,
        started: float,
        tenant_uid: uuid.UUID | None = None,
    ) -> InvitationServiceError:
        # Retryable failures are recoverable (the executor tries again): a warning. A permanent
        # one needs attention: an error, logged once more by the executor when it gives up.
        # ``already_member`` is logged WARNING/skipped here: skipped when the caller is repeating
        # its first call (the lost 202 case, ``executor/senders/invite.py``); on a first call the
        # caller treats it as a refusal and logs the failure itself.
        already_member = code == ALREADY_MEMBER
        emit = log.warning if retryable or already_member else log.error
        if already_member:
            outcome = "skipped"
        else:
            # a retryable failure is tried again by the executor (WARNING, retry); a permanent
            # one cannot go further (ERROR, failure). The attempt count is the executor's own
            # (``action_send_failed``), not known here.
            outcome = "retry" if retryable else "failure"
        emit(
            "invitation_service_called",
            category="integration",
            outcome=outcome,
            target_system="invitation_service",
            result="already_member" if already_member else "failed",
            error_code=code,
            retryable=retryable,
            status_code=status_code,
            tenant_uid=str(tenant_uid) if tenant_uid else None,
            duration_ms=round((time.monotonic() - started) * 1000, 1),
        )
        return InvitationServiceError(code, retryable=retryable, status_code=status_code)


def _names(first_name: str | None, last_name: str | None) -> dict[str, str]:
    """The name fields of a request body, only those there are (the service defaults the rest)."""
    return {
        **({"first_name": first_name} if first_name else {}),
        **({"last_name": last_name} if last_name else {}),
    }


def _classify(response: httpx.Response) -> tuple[str, bool]:
    """The error code and whether trying again can help, from a non-202 answer.

    Only the ``code`` and ``retryable`` of a structured ``detail`` are read; a plain-string detail
    (which may repeat what was sent) is never copied.
    """
    status_code = response.status_code
    detail: Any = None
    try:
        body = response.json()
        detail = body.get("detail") if isinstance(body, dict) else None
    except ValueError:
        detail = None
    code = f"http_{status_code}"
    retryable = status_code in _RETRY_STATUSES
    if isinstance(detail, dict):
        found = detail.get("code")
        if isinstance(found, str) and found.replace("_", "").isalnum() and len(found) <= 64:
            code = found
        flag = detail.get("retryable")
        if isinstance(flag, bool):
            retryable = flag
    if status_code in (401, 403):
        # Our key is wrong or not admitted: nothing a retry fixes. Someone has to correct the setup.
        return "not_authorised", False
    return code, retryable
