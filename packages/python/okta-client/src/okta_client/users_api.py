"""Client for the Okta Users API: create, look up and activate users.

Okta has no "send this address an email" call; the invitation email is a side
effect of activating a user with `sendEmail=true`. The email text itself
("Welcome aboard", ...) is the *User Activation* template in Okta Admin
(Customizations -> Emails), not something this client renders.

Only the calls the invitation flow needs are implemented. The activation response carries
an `activationToken`/`activationUrl`; it is deliberately discarded so it can
never reach a log line or an API response.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx
import structlog

from okta_client.exchange_archive import ExchangeSink, record_exchange
from okta_client.oauth import OktaOAuthTokenProvider, OktaTokenError
from okta_client.response_log import OktaResponseLog, endpoint_template
from okta_client.retry import RetryPolicy, is_retryable_status, retry_delay

log = structlog.get_logger(__name__)

# A timeout, a refused or dropped connection: the next try may well work. Anything else httpx
# raises (a bad URL, a decoding problem) is a bug, and retrying it would not help.
_RETRYABLE_TRANSPORT_ERRORS = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)

# The request never reached Okta, so repeating it cannot duplicate a side effect.
_NEVER_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


class OktaError(Exception):
    """Okta answered with an error (or could not be reached).

    ``status_code`` and ``code`` (Okta's ``errorCode``) say what happened. ``request_id`` is
    Okta's ``X-Okta-Request-Id``, the value Okta support asks for. None of them holds personal data.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code  # Okta errorCode, e.g. E0000001
        self.request_id = request_id


class OktaUserExistsError(OktaError):
    """A user with this login already exists in Okta."""


class OktaValidationError(OktaError):
    """Okta refused the request's content (400 E0000001, for example a profile field too long).

    ``causes`` are Okta's ``errorCauses`` summaries ("firstName: ..."): the field and the rule,
    for the caller to correct the input. Retrying the same request cannot succeed.
    """

    def __init__(self, message: str, *, causes: list[str], **kwargs: Any):
        super().__init__(message, **kwargs)
        self.causes = causes


class OktaRateLimitError(OktaError):
    """Okta kept answering 429 (or asked for a longer wait than the retry budget allows)."""


class OktaUnavailableError(OktaError):
    """Okta could not be reached, or kept answering 5xx, after the retries."""


class OktaOutcomeUnknownError(OktaUnavailableError):
    """A call that must not be repeated (activate, reactivate) was answered 5xx.

    Okta may already have acted on it and sent the email, so a second attempt could send another
    one and invalidate the first link. The caller checks before sending again.
    """


class OktaAuthError(OktaError):
    """401, or no access token could be obtained: the credentials are missing, wrong or expired.

    Retrying cannot help; fix the API token, or the service app (client id, key, scopes).
    """


def _correlation_headers() -> dict[str, str]:
    """The caller's correlation ID as `X-Request-ID`, so Okta's system log and ours can be matched.

    Same rule as `onboard_logging.correlation_headers` (this package does not depend on it): the
    `request_id` the correlation middleware bound. Empty outside a request. Okta ignores the
    header; its own id comes back as `x-okta-request-id` and is logged separately.
    """
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    return {"X-Request-ID": request_id} if isinstance(request_id, str) and request_id else {}


class OktaUsersApiClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        response_log: OktaResponseLog | None = None,
        exchange_sink: ExchangeSink | None = None,
        *,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] | None = None,
        token_provider: OktaOAuthTokenProvider | None = None,
    ):
        self._http = http
        # When set, every call carries `Authorization: Bearer <access token>` from this provider
        # (the OAuth service app). Otherwise the client's own default headers (SSWS) apply.
        self._token_provider = token_provider
        self._response_log = response_log or OktaResponseLog()
        self._exchange_sink = exchange_sink
        # The last three exist so tests can run the retry logic without really waiting.
        self._retry = retry or RetryPolicy()
        self._sleep = sleep or asyncio.sleep
        self._rng = rng or random.Random()
        self._clock = clock or time.time

    @classmethod
    def from_config(
        cls,
        *,
        org_url: str,
        api_token: str | None = None,
        token_provider: OktaOAuthTokenProvider | None = None,
        timeout_seconds: float = 10.0,
        response_log_file: str | None = None,
        exchange_sink: ExchangeSink | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        retry: RetryPolicy | None = None,
    ) -> OktaUsersApiClient:
        """Build a client for one Okta org, authenticated with exactly one of two credentials.

        `token_provider` (an OAuth service app, see okta_client.oauth) is the way to run deployed:
        calls carry a short-lived Bearer access token. `api_token` is a static SSWS token, kept
        for local development. Neither is ever logged.

        `exchange_sink`, when given, receives a masked copy of every request and response.
        """
        if (api_token is None) == (token_provider is None):
            raise ValueError("give exactly one of api_token and token_provider")
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if api_token is not None:
            headers["Authorization"] = f"SSWS {api_token}"
        http = httpx.AsyncClient(
            base_url=org_url,
            headers=headers,
            timeout=timeout_seconds,
            transport=transport,
        )
        return cls(
            http,
            OktaResponseLog(response_log_file),
            exchange_sink,
            retry=retry,
            token_provider=token_provider,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _next_delay(
        self, response: httpx.Response | None, retries_done: int, waited: float
    ) -> float | None:
        """Seconds to wait before the next try, or None when it is time to give up.

        Gives up after ``max_retries`` retries, or when the wait would push the total waiting
        past ``max_total_wait`` (for example Okta asks for 60 s and the budget is 10 s).
        """
        if retries_done >= self._retry.max_retries:
            return None
        delay = retry_delay(response, retries_done, self._retry, now=self._clock(), rng=self._rng)
        if waited + delay > self._retry.max_total_wait:
            return None
        return delay

    @staticmethod
    def _log_retry(
        method: str,
        url: str,
        retry_number: int,
        delay: float,
        *,
        status_code: int | None = None,
        code: str | None = None,
        failure: str | None = None,
    ) -> None:
        """One line per retry. The path is the template: after /users/ it can be an email."""
        log.warning(
            "okta_request_retry",
            method=method,
            path=endpoint_template(url),
            retry=retry_number,
            delay_ms=round(delay * 1000),
            status_code=status_code,
            okta_error_code=code,
            failure=failure,
        )

    async def _send(
        self, method: str, url: str, *, safe_to_repeat: bool = True, **kwargs: Any
    ) -> Any:
        """Send one call, retrying a rate limit, a 5xx and a transport failure with a back-off.

        With ``safe_to_repeat=False`` (calls with a side effect, such as sending an email) only
        a retry that cannot duplicate the effect is made: a 429 (Okta refused the call) or a
        failure to connect (the request never left). A 5xx, a read timeout or a dropped
        connection may have happened after Okta acted, so those fail at once.

        Every attempt is a real HTTP exchange, so each one is written to the response log and the
        exchange archive. The request is built again for each attempt.
        """
        retries_done = 0
        waited = 0.0
        token_refreshed = False
        nonce_retried = False
        while True:
            try:
                token = await self._bearer_token()
            except OktaTokenError as exc:
                # Fetching a token has no side effect on the call, so it is always safe to repeat.
                if exc.retryable:
                    delay = self._next_delay(exc.response, retries_done, waited)
                    if delay is not None:
                        retries_done += 1
                        self._log_retry(
                            method,
                            url,
                            retries_done,
                            delay,
                            status_code=exc.status_code,
                            code=exc.code,
                            failure="token_unavailable",
                        )
                        await self._sleep(delay)
                        waited += delay
                        continue
                    raise OktaUnavailableError(
                        "Okta access token unavailable", status_code=exc.status_code, code=exc.code
                    ) from exc
                if exc.status_code is None:
                    # Okta refused nothing: the key could not be read or the reply was unusable.
                    raise OktaAuthError(
                        f"Okta access token could not be obtained: {exc}", code=exc.code
                    ) from exc
                raise OktaAuthError(
                    "Okta refused the service app credentials",
                    status_code=exc.status_code,
                    code=exc.code,
                ) from exc
            provider = self._token_provider
            # Set only when this call carries a DPoP proof (a token and a provider with DPoP on).
            proof_provider = (
                provider
                if token is not None and provider is not None and provider.dpop_enabled
                else None
            )
            dpop = proof_provider is not None
            scheme = "DPoP" if dpop else "Bearer"
            headers = _correlation_headers()
            if token is not None:
                headers["Authorization"] = f"{scheme} {token}"
            request = self._http.build_request(method, url, headers=headers, **kwargs)
            if proof_provider is not None and token is not None:
                # The proof names the exact URL, so it is signed once the request is built.
                request.headers["DPoP"] = proof_provider.dpop_proof(method, str(request.url), token)
            started = time.perf_counter()
            try:
                response = await self._http.send(request)
            except httpx.HTTPError as exc:
                duration_ms = (time.perf_counter() - started) * 1000
                # Class name only: httpx messages can include the request URL.
                failure = type(exc).__name__
                self._response_log.record(
                    method=method,
                    path=url,
                    status_code=None,
                    duration_ms=duration_ms,
                    failure=failure,
                )
                record_exchange(
                    self._exchange_sink, request, None, duration_ms=duration_ms, failure=failure
                )
                delay = (
                    self._next_delay(None, retries_done, waited)
                    if isinstance(exc, _RETRYABLE_TRANSPORT_ERRORS)
                    and (safe_to_repeat or isinstance(exc, _NEVER_SENT_ERRORS))
                    else None
                )
                if delay is None:
                    if not safe_to_repeat and not isinstance(exc, _NEVER_SENT_ERRORS):
                        # The request may have reached Okta before the reply was lost.
                        raise OktaOutcomeUnknownError(f"Okta unreachable ({failure})") from exc
                    raise OktaUnavailableError(f"Okta unreachable ({failure})") from exc
                retries_done += 1
                self._log_retry(method, url, retries_done, delay, failure=failure)
                await self._sleep(delay)
                waited += delay
                continue

            duration_ms = (time.perf_counter() - started) * 1000
            record_exchange(self._exchange_sink, request, response, duration_ms=duration_ms)
            if proof_provider is not None:
                # A server may rotate its nonce on any answer, a success included (RFC 9449 8.2):
                # keep the newest so the next proof does not cost a challenge round trip.
                proof_provider.remember_nonce(response.headers.get("dpop-nonce"))
            if response.is_success:
                self._response_log.record(
                    method=method,
                    path=url,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                )
                return response.json() if response.content else {}

            try:
                err = response.json()
            except ValueError:
                err = {}
            code = err.get("errorCode") if isinstance(err, dict) else None
            summary = err.get("errorSummary", "") if isinstance(err, dict) else ""
            cause_list = (
                [str(c.get("errorSummary", "")) for c in (err.get("errorCauses") or [])]
                if isinstance(err, dict)
                else []
            )
            causes = " ".join(cause_list)
            self._response_log.record(
                method=method,
                path=url,
                status_code=response.status_code,
                duration_ms=duration_ms,
                okta_error_code=code,
                okta_error_summary=summary,
                okta_error_causes=cause_list,
            )
            request_id = response.headers.get("x-okta-request-id")
            status_code = response.status_code
            if status_code == 400 and "already exists" in f"{summary} {causes}".lower():
                raise OktaUserExistsError(
                    "user already exists", status_code=400, code=code, request_id=request_id
                )
            if status_code == 400 and code == "E0000001":
                raise OktaValidationError(
                    "Okta refused the request's content",
                    causes=[c for c in cause_list if c],
                    status_code=400,
                    code=code,
                    request_id=request_id,
                )
            if (
                dpop
                and self._token_provider is not None
                and status_code == 401  # RFC 9449 9: a resource server challenges with 401
                and not nonce_retried
                and response.headers.get("dpop-nonce")
                and "use_dpop_nonce" in response.headers.get("www-authenticate", "")
            ):
                # The resource server wants its nonce in the proof; it did nothing, so repeat.
                nonce_retried = True
                self._token_provider.remember_nonce(response.headers.get("dpop-nonce"))
                log.warning("okta_dpop_nonce_requested", path=endpoint_template(url))
                continue
            if (
                status_code == 401
                and dpop
                and 'error="invalid_dpop_proof"' in response.headers.get("www-authenticate", "")
            ):
                # The proof was refused (a clock that is off, a malformed proof), not the token:
                # a new token would not help, so do not throw a good one away.
                log.error("okta_dpop_proof_rejected", path=endpoint_template(url))
                raise OktaAuthError(
                    "Okta refused the DPoP proof",
                    status_code=401,
                    code="invalid_dpop_proof",
                    request_id=request_id,
                )
            if status_code == 401 and self._token_provider is not None and not token_refreshed:
                # The access token was refused (revoked, or expired earlier than it said). Okta
                # rejected the call before acting, so asking for a new token and repeating is safe.
                token_refreshed = True
                self._token_provider.invalidate(token)
                log.warning("okta_token_rejected", path=endpoint_template(url))
                continue
            if is_retryable_status(status_code) and (safe_to_repeat or status_code == 429):
                delay = self._next_delay(response, retries_done, waited)
                if delay is not None:
                    retries_done += 1
                    self._log_retry(
                        method, url, retries_done, delay, status_code=status_code, code=code
                    )
                    await self._sleep(delay)
                    waited += delay
                    continue
                error_class: type[OktaError] = (
                    OktaRateLimitError if status_code == 429 else OktaUnavailableError
                )
            elif is_retryable_status(status_code):
                # A 5xx on a call that must not be repeated (activate and reactivate send an
                # email; a 429 never reaches here): one attempt, correctly. It is an Okta outage,
                # but Okta may have acted before it failed, so the outcome is unknown (MPL344-D11).
                error_class = OktaOutcomeUnknownError
            elif status_code == 401:
                error_class = OktaAuthError
            else:
                error_class = OktaError
            raise error_class(
                f"Okta returned HTTP {status_code}",
                status_code=status_code,
                code=code,
                request_id=request_id,
            )

    async def _request(
        self, method: str, url: str, *, safe_to_repeat: bool = True, **kwargs: Any
    ) -> dict[str, Any]:
        """`_send` for calls that answer with a JSON object (anything else reads as empty)."""
        body = await self._send(method, url, safe_to_repeat=safe_to_repeat, **kwargs)
        return body if isinstance(body, dict) else {}

    async def _request_list(
        self, method: str, url: str, *, safe_to_repeat: bool = True, **kwargs: Any
    ) -> list[Any]:
        """`_send` for calls that answer with a JSON array (anything else reads as empty)."""
        body = await self._send(method, url, safe_to_repeat=safe_to_repeat, **kwargs)
        return body if isinstance(body, list) else []

    async def _bearer_token(self) -> str | None:
        """The access token for this attempt, or None when the client uses its SSWS default."""
        if self._token_provider is None:
            return None
        return await self._token_provider.get_token()

    async def create_staged_user(self, *, email: str, first_name: str, last_name: str) -> str:
        """POST /api/v1/users?activate=false -> the new user's id (status STAGED)."""
        body = await self._request(
            "POST",
            "/api/v1/users",
            params={"activate": "false"},
            json={
                "profile": {
                    "login": email,
                    "email": email,
                    "firstName": first_name,
                    "lastName": last_name,
                }
            },
        )
        return _user_id(body)

    async def get_user(self, login: str) -> dict[str, Any]:
        """GET /api/v1/users/{login} -> {"id": ..., "status": ...}."""
        body = await self._request("GET", f"/api/v1/users/{_login_segment(login)}")
        return {"id": _user_id(body), "status": str(body.get("status", ""))}

    async def get_user_state(self, login: str) -> UserState:
        """GET /api/v1/users/{login} -> id, status and when the password last changed."""
        body = await self._request("GET", f"/api/v1/users/{_login_segment(login)}")
        return UserState(
            id=_user_id(body),
            status=str(body.get("status", "")),
            password_changed=_parse_time(body.get("passwordChanged")),
        )

    async def activate_and_send_email(self, user_id: str) -> None:
        """POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true."""
        await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/lifecycle/activate",
            safe_to_repeat=False,  # sends an email and may reissue the activation token
            params={"sendEmail": "true"},
        )

    async def resend_activation(self, user_id: str) -> None:
        """POST /users/{id}/lifecycle/reactivate?sendEmail=true (user already PROVISIONED)."""
        await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/lifecycle/reactivate",
            safe_to_repeat=False,  # sends an email and may reissue the activation token
            params={"sendEmail": "true"},
        )

    async def reset_factors(self, user_id: str) -> None:
        """POST /api/v1/users/{id}/lifecycle/reset_factors: removes every enrolled factor
        (passkey, email, ...), so the person sets them all up again. Safe to repeat: a user with
        nothing enrolled is reset to the same state."""
        await self._request(
            "POST", f"/api/v1/users/{quote(user_id, safe='')}/lifecycle/reset_factors"
        )
        log.info("okta_factors_reset", okta_user_id=user_id)

    # --- WebAuthn passkeys (lost-passkey replacement, 3.12) -----------------------------------

    async def list_webauthn_factors(self, user_id: str) -> list[WebAuthnFactor]:
        """GET /users/{id}/factors, only the passkeys (ACTIVE or still PENDING_ACTIVATION)."""
        body = await self._request_list("GET", f"/api/v1/users/{quote(user_id, safe='')}/factors")
        return [
            WebAuthnFactor(
                id=str(item["id"]),
                status=str(item.get("status", "")),
                credential_id=_credential_id(item),
            )
            for item in body
            if isinstance(item, dict) and item.get("factorType") == "webauthn" and item.get("id")
        ]

    async def start_webauthn_enrolment(self, user_id: str) -> WebAuthnEnrolment:
        """POST /users/{id}/factors (webauthn): a pending passkey and its creation options.

        The options go to the browser (navigator.credentials.create). The pending factor stays
        PENDING_ACTIVATION until `activate_webauthn_enrolment`; `delete_factor` abandons it.
        """
        body = await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/factors",
            safe_to_repeat=False,  # a repeat could leave a second pending factor
            json={"factorType": "webauthn", "provider": "FIDO"},
        )
        activation = (body.get("_embedded") or {}).get("activation")
        if not body.get("id") or not isinstance(activation, dict):
            raise OktaError("Okta did not return passkey creation options")
        factor_id = _user_id(body)
        log.info("okta_webauthn_enrolment_started", factor_id=factor_id)
        return WebAuthnEnrolment(factor_id=factor_id, creation_options=activation)

    async def activate_webauthn_enrolment(
        self, user_id: str, factor_id: str, *, attestation: str, client_data: str
    ) -> None:
        """POST /users/{id}/factors/{factorId}/lifecycle/activate with what the browser made.

        `attestation` and `clientData` are the base64 values from the new credential's response.
        Okta rejects the call (OktaError, 400) when the attestation or the origin is wrong.
        """
        await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/factors/{quote(factor_id, safe='')}"
            "/lifecycle/activate",
            safe_to_repeat=False,
            json={"attestation": attestation, "clientData": client_data},
        )
        log.info("okta_webauthn_enrolment_activated", factor_id=factor_id)

    async def delete_factor(self, user_id: str, factor_id: str) -> None:
        """DELETE /users/{id}/factors/{factorId}: removes one factor (a lost passkey, or a
        pending one that was never activated)."""
        await self._request(
            "DELETE",
            f"/api/v1/users/{quote(user_id, safe='')}/factors/{quote(factor_id, safe='')}",
            safe_to_repeat=False,  # a repeat after success would answer 404
        )
        log.info("okta_factor_deleted", factor_id=factor_id)


@dataclass(frozen=True)
class UserState:
    """An Okta user's id, status and when the password last changed (timezone aware, or None)."""

    id: str
    status: str
    password_changed: datetime | None


def _login_segment(login: str) -> str:
    """A login (an email) as a path segment, keeping ``@`` as it is.

    ``@`` is allowed in a path segment, and Okta's DPoP check refused a read whose path had it
    percent-encoded (``%40``) while the proof's ``htu`` said the same: with the character left
    alone, the URL and the ``htu`` read the same whichever way Okta compares it (MPL-1057).
    """
    return quote(login, safe="@")


def _user_id(body: dict[str, Any]) -> str:
    """The id in an Okta answer; OktaError (not KeyError) when the answer has none."""
    value = body.get("id")
    if not value:
        raise OktaError("Okta answered without an id")
    return str(value)


def _parse_time(value: object) -> datetime | None:
    """Okta's ISO 8601 timestamp as an aware datetime (no offset means UTC), or None."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as e:
        raise OktaError("Okta answered with a timestamp that could not be read") from e
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class WebAuthnFactor:
    """A passkey on a user. `credential_id` is Okta's profile.credentialId (None while pending)."""

    id: str
    status: str
    credential_id: str | None


@dataclass(frozen=True)
class WebAuthnEnrolment:
    """A passkey Okta has started to enrol: its factor id and the browser creation options."""

    factor_id: str
    creation_options: dict[str, Any]


def _credential_id(item: dict[str, Any]) -> str | None:
    profile = item.get("profile")
    value = profile.get("credentialId") if isinstance(profile, dict) else None
    return str(value) if value else None
