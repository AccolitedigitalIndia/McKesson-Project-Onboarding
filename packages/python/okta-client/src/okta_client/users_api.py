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


class OktaRateLimitError(OktaError):
    """Okta kept answering 429 (or asked for a longer wait than the retry budget allows)."""


class OktaUnavailableError(OktaError):
    """Okta could not be reached, or kept answering 5xx, after the retries."""


class OktaAuthError(OktaError):
    """401, or no access token could be obtained: the credentials are missing, wrong or expired.

    Retrying cannot help; fix the API token, or the service app (client id, key, scopes).
    """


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

    async def _request(
        self, method: str, url: str, *, safe_to_repeat: bool = True, **kwargs: Any
    ) -> dict[str, Any]:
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
            headers = {"Authorization": f"Bearer {token}"} if token is not None else None
            request = self._http.build_request(method, url, headers=headers, **kwargs)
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
                    raise OktaUnavailableError(f"Okta unreachable ({failure})") from exc
                retries_done += 1
                self._log_retry(method, url, retries_done, delay, failure=failure)
                await self._sleep(delay)
                waited += delay
                continue

            duration_ms = (time.perf_counter() - started) * 1000
            record_exchange(self._exchange_sink, request, response, duration_ms=duration_ms)
            if response.is_success:
                self._response_log.record(
                    method=method,
                    path=url,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                )
                body = response.json() if response.content else {}
                return body if isinstance(body, dict) else {}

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
        return str(body["id"])

    async def get_user(self, login: str) -> dict[str, Any]:
        """GET /api/v1/users/{login} -> {"id": ..., "status": ...}."""
        body = await self._request("GET", f"/api/v1/users/{quote(login, safe='')}")
        return {"id": str(body["id"]), "status": str(body.get("status", ""))}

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
