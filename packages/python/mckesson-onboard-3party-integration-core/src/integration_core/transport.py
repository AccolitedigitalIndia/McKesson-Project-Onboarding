"""The HTTP layer every connector calls through (ADR-0011 D3, D4, D5).

``HttpTransport.request`` sends one request and handles what is the same for every vendor:

* timeouts (connect, request, response and a hard ceiling for one attempt: ``config.Timeouts``);
* a short retry for a blip, with ``Retry-After`` and jitter (``retry.py``);
* the split between "the request never left" (always safe to repeat) and "the request may have
  been processed" (repeated only when the operation is idempotent);
* the shared error classes (``errors.py``), so the runner never reads a vendor's status code;
* authentication: with ``auth`` (OAuth client credentials, ``auth.py``) every attempt carries a
  current token, and a 401 renews it once;
* the correlation id, an optional idempotency key, and one ``ExchangeRecord`` per attempt
  when the audit (``config.AuditConfig``) is enabled and a sink is given.

It does not read the body. A vendor may answer 200 with an error inside (the NPI registry does),
a 404 may be a normal "not found", and only the connector knows which. The transport raises for
transport failures, exhausted retries and 401/403, and returns every other response as it is; use
``check_status`` for the plain "anything but these is a failure" rule.

Logs carry ids, status numbers and timings only, never a URL's query, a header or a body.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Container, Mapping
from typing import Any

import httpx
from mckesson_logging import correlation_headers, get_logger

from integration_core.auth import RequestAuth
from integration_core.config import AuditConfig, Timeouts
from integration_core.errors import (
    AuthError,
    IntegrationError,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    UnexpectedResponseError,
)
from integration_core.exchange import (
    ExchangeRecord,
    ExchangeSink,
    capture_body,
    strip_secret_headers,
    strip_url_secrets,
)
from integration_core.ratelimit import RateLimiter
from integration_core.retry import (
    RetryPolicy,
    is_retryable_status,
    retry_after_seconds,
    retry_delay,
)

log = get_logger(__name__)

# The request never left this machine, so repeating it cannot duplicate a side effect.
_NEVER_SENT = (httpx.ConnectError, httpx.ConnectTimeout)
# A timeout, a dropped connection, a half answer: the vendor may have acted on the request.
_MAYBE_SENT = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, TimeoutError)
# The vendor answered, and we could not use the answer: what it was asked to do has happened.
_ANSWERED_UNREADABLE = (httpx.DecodingError, httpx.TooManyRedirects)


class HttpTransport:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        adapter: str,
        retry: RetryPolicy | None = None,
        timeouts: Timeouts | None = None,
        sink: ExchangeSink | None = None,
        audit: AuditConfig | None = None,
        store_bodies: bool = False,
        limiter: RateLimiter | None = None,
        auth: RequestAuth | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._http = http
        self._adapter = adapter
        self._retry = retry or RetryPolicy()
        self._timeouts = timeouts or Timeouts()
        self._sink = sink
        self._audit = audit or AuditConfig()
        # Bodies are archived only when the adapter says its data may be kept (public data, or
        # cleared by a data-classification decision) AND the framework-wide setting allows it.
        # Off for a new adapter: its bodies can hold personal data, and the archive keeps 7 years.
        self._store_bodies = store_bodies and self._audit.store_bodies
        self._limiter = limiter
        self._auth = auth
        # The last three exist so tests can run the retry logic without really waiting.
        self._sleep = sleep or asyncio.sleep
        self._rng = rng or random.Random()
        self._clock = clock or time.time

    async def request(
        self,
        method: str,
        url: str,
        *,
        operation: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        content: bytes | None = None,
        idempotent: bool,
        idempotency_key: str | None = None,
        idempotency_header: str | None = None,
    ) -> httpx.Response:
        """Send the request and return the response, or raise an ``IntegrationError``.

        ``idempotent`` says whether sending the same request twice is harmless (a read, or a write
        the vendor deduplicates with ``idempotency_key``). It decides what happens when the answer
        was lost: repeat the call, or give up with ``OutcomeUnknownError``.
        """
        correlation = correlation_headers()
        request_id = next(iter(correlation.values()), None)
        sent_headers: dict[str, str] = {**correlation, **(headers or {})}
        if idempotency_key and idempotency_header:
            sent_headers[idempotency_header] = idempotency_key
        request = self._http.build_request(
            method,
            url,
            params=params,
            headers=sent_headers,
            json=json,
            content=content,
            timeout=httpx.Timeout(
                self._timeouts.total,
                connect=self._timeouts.connect,
                read=self._timeouts.response,
                write=self._timeouts.request,
            ),
        )
        waited = 0.0
        attempt = 0
        token_renewed = False
        while True:
            attempt += 1
            if self._limiter is not None:
                await self._limiter.acquire()
            if self._auth is not None:
                # per attempt, so a token that expired while we waited is never sent
                request.headers.update(await self._auth.headers())
            began = time.monotonic()
            response: httpx.Response | None = None
            failure: Exception | None = None
            try:
                async with asyncio.timeout(self._timeouts.total):
                    response = await self._http.send(request)
            except _NEVER_SENT as exc:
                failure = exc
            except _MAYBE_SENT as exc:
                failure = exc
            except _ANSWERED_UNREADABLE as exc:
                await self._record(
                    operation, request, None, exc, attempt, began, request_id, idempotency_key
                )
                code = type(exc).__name__
                if idempotent:
                    raise UnexpectedResponseError(
                        "the vendor's answer could not be read",
                        adapter=self._adapter,
                        operation=operation,
                        code=code,
                    ) from None
                # not a read: the vendor may have done what it was asked, so do not repeat it
                raise OutcomeUnknownError(
                    "the vendor answered, but the answer could not be read",
                    adapter=self._adapter,
                    operation=operation,
                    code=code,
                ) from None
            except httpx.HTTPError as exc:
                # a bad URL or an unsupported scheme is a bug: repeating it would not help
                await self._record(
                    operation, request, None, exc, attempt, began, request_id, idempotency_key
                )
                raise PermanentError(
                    "the request could not be made",
                    adapter=self._adapter,
                    operation=operation,
                    code=type(exc).__name__,
                ) from None
            duration_ms = round((time.monotonic() - began) * 1000, 2)
            await self._record(
                operation, request, response, failure, attempt, began, request_id, idempotency_key
            )

            if response is not None and not is_retryable_status(response.status_code):
                if response.status_code == 401 and self._auth is not None and not token_renewed:
                    # the token may have been revoked or expired early: one new token, one more try
                    token_renewed = True
                    await self._auth.invalidate()
                    log.warning(
                        "integration_token_refused",
                        adapter=self._adapter,
                        operation=operation,
                        duration_ms=duration_ms,
                    )
                    continue
                if response.status_code in (401, 403):
                    raise AuthError(
                        "the credentials were refused",
                        adapter=self._adapter,
                        operation=operation,
                        status_code=response.status_code,
                        code=f"http_{response.status_code}",
                    )
                log.info(
                    "integration_request_completed",
                    adapter=self._adapter,
                    operation=operation,
                    status_code=response.status_code,
                    attempts=attempt,
                    duration_ms=duration_ms,
                )
                return response

            # failed attempt: a connection that never opened, a lost answer, or a retryable status
            never_sent = isinstance(failure, _NEVER_SENT)
            # 429 means the vendor did not act on it; a 5xx or a lost answer means it may have
            rate_limited = response is not None and response.status_code == 429
            safe_to_repeat = never_sent or idempotent or rate_limited
            error_type = type(failure).__name__ if failure is not None else None
            status_code = response.status_code if response is not None else None
            code = f"http_{status_code}" if status_code is not None else (error_type or "failed")

            delay: float | None = None
            if safe_to_repeat and attempt <= self._retry.max_retries:
                delay = retry_delay(
                    response, attempt - 1, self._retry, now=self._clock(), rng=self._rng
                )
                if waited + delay > self._retry.max_total_wait:
                    delay = None
            log.warning(
                "integration_attempt_failed",
                adapter=self._adapter,
                operation=operation,
                attempt=attempt,
                status_code=status_code,
                error_type=error_type,
                will_retry=delay is not None,
                duration_ms=duration_ms,
            )
            if delay is not None:
                waited += delay
                await self._sleep(delay)
                continue
            raise self._final_error(
                operation, code, status_code, response, safe_to_repeat=safe_to_repeat
            )

    def _final_error(
        self,
        operation: str,
        code: str,
        status_code: int | None,
        response: httpx.Response | None,
        *,
        safe_to_repeat: bool,
    ) -> IntegrationError:
        fields: dict[str, Any] = {
            "adapter": self._adapter,
            "operation": operation,
            "status_code": status_code,
            "code": code,
            "retry_after": retry_after_seconds(response, now=self._clock()),
        }
        if safe_to_repeat:
            return RetryableError("the vendor could not be reached or kept failing", **fields)
        return OutcomeUnknownError("the vendor may have processed the request", **fields)

    async def _record(
        self,
        operation: str,
        request: httpx.Request,
        response: httpx.Response | None,
        failure: Exception | None,
        attempt: int,
        began: float,
        request_id: str | None,
        idempotency_key: str | None,
    ) -> None:
        if self._sink is None or not self._audit.enabled:
            return
        record = ExchangeRecord(
            adapter=self._adapter,
            operation=operation,
            method=request.method,
            url=strip_url_secrets(str(request.url)),
            attempt=attempt,
            request_headers=strip_secret_headers(dict(request.headers)),
            request_body=capture_body(
                request.content,
                max_bytes=self._audit.max_body_bytes,
                store=self._store_bodies,
            ),
            status_code=response.status_code if response is not None else None,
            response_body=capture_body(
                response.content,
                max_bytes=self._audit.max_body_bytes,
                store=self._store_bodies,
            )
            if response is not None
            else None,
            error=type(failure).__name__ if failure is not None else None,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
            request_id=request_id,
            idempotency_key=idempotency_key,
        )
        try:
            await self._sink.record(record)
        except Exception as exc:  # a failed write must never fail the vendor call
            log.warning(
                "exchange_record_failed", adapter=self._adapter, error_type=type(exc).__name__
            )


def check_status(
    response: httpx.Response,
    *,
    adapter: str,
    operation: str,
    accept: Container[int] = frozenset({200}),
) -> httpx.Response:
    """Return the response if its status is accepted; otherwise raise ``PermanentError``.

    For the common rule "only these statuses are an answer". A connector that reads a 404 as
    "not found" puts 404 in ``accept`` and decides from the body.
    """
    if response.status_code in accept:
        return response
    raise PermanentError(
        "the vendor refused the request",
        adapter=adapter,
        operation=operation,
        status_code=response.status_code,
        code=f"http_{response.status_code}",
    )
