"""The executor: one generic way to ask a third-party service a question and keep the exchange.

    result = await executor.execute(ThirdPartyService.NPI_LOOKUP, {"npi": "1467949560"})
    data = json.loads(result.body)   # the caller parses; this module never does

Steps: look up the service, validate the caller's context, build the request, add authentication,
send it (bounded body, retry for idempotent calls), archive the exchange, return the raw answer and
an id for the archive record. An HTTP error status is returned, never raised: what a 404 or a 429
means is the caller's decision. Only "no response at all" (`ThirdPartyUnavailable`), an oversized
body, a bad context and a bad configuration raise.

Logging (ADR-0005): ids, service name, status, attempts and duration only. Never the context values
(an NPI), the URL, the headers or the body.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from mckesson_logging import get_logger

from thirdparty_client.archive import ExchangeSink, build_record, safe_submit
from thirdparty_client.auth import apply_auth
from thirdparty_client.errors import (
    ThirdPartyConfigError,
    ThirdPartyResponseTooLarge,
    ThirdPartyUnavailable,
)
from thirdparty_client.retry import backoff_delay, default_jitter, is_retryable_status
from thirdparty_client.secrets import SecretReader
from thirdparty_client.services import (
    SERVICES,
    ServiceConfig,
    ThirdPartyService,
    validate_context,
)

log = get_logger(__name__)

USER_AGENT = "onboard-thirdparty-client/1.0"


@dataclass(frozen=True)
class ThirdPartyResult:
    response_id: str  # the archive record id (also returned when archiving is off)
    status_code: int
    headers: Mapping[str, str]
    body: bytes  # raw, as the service sent it (transfer-decoded), never parsed here
    attempts: int


@dataclass(frozen=True)
class _Received:
    status_code: int
    headers: dict[str, str]
    body: bytes | None  # None when it went over the cap
    too_large: bool = False


class ThirdPartyExecutor:
    def __init__(
        self,
        *,
        sink: ExchangeSink | None = None,
        secrets: SecretReader | None = None,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = default_jitter,
        services: Mapping[ThirdPartyService, ServiceConfig] = SERVICES,
    ) -> None:
        self._sink = sink
        self._secrets = secrets
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(follow_redirects=False)
        self._sleep = sleep
        self._jitter = jitter
        self._services = services

    async def aclose(self) -> None:
        """Close the HTTP client, unless it was handed in (its owner closes it)."""
        if self._owns_client:
            await self._client.aclose()

    async def execute(
        self, service: ThirdPartyService, context: Mapping[str, Any]
    ) -> ThirdPartyResult:
        config = self._services.get(service)
        if config is None:
            raise ThirdPartyConfigError(f"service {service.value} is not configured")
        ctx = validate_context(config, context)  # a bad context raises here: nothing is sent

        params = dict(config.static_query)
        for param, field_name in config.query_map.items():
            value = getattr(ctx, field_name, None)
            if value is not None:
                params[param] = str(value)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        apply_auth(config, headers, self._secrets)
        request = self._client.build_request(
            config.method,
            config.base_url + config.path,
            params=params,
            headers=headers,
            timeout=httpx.Timeout(config.timeout_s, connect=config.connect_timeout_s),
        )

        response_id = str(uuid.uuid4())
        started = time.monotonic()
        attempts = 0
        attempt_log: list[dict[str, Any]] = []  # the attempts that were retried, for the archive
        while True:
            attempts += 1
            try:
                received = await self._send_once(config, request)
            except httpx.RequestError as exc:
                error = type(exc).__name__  # the class only: a message can hold a URL
                if (
                    isinstance(exc, httpx.TransportError)
                    and attempts < config.retry.max_attempts
                    and await self._wait(config, service, attempts, started, None, error)
                ):
                    attempt_log.append({"attempt": attempts, "error": error})
                    continue
                self._archive(
                    config,
                    service,
                    request,
                    response_id,
                    None,
                    attempts,
                    started,
                    error,
                    attempt_log,
                )
                log.error(
                    "thirdparty_call_failed",
                    service=service.value,
                    error=error,
                    attempts=attempts,
                    duration_ms=_ms(started),
                    response_id=response_id,
                )
                raise ThirdPartyUnavailable(error, attempts, response_id) from None
            if received.too_large:
                failure = ThirdPartyResponseTooLarge.__name__
                self._archive(
                    config,
                    service,
                    request,
                    response_id,
                    received,
                    attempts,
                    started,
                    failure,
                    attempt_log,
                )
                log.error(
                    "thirdparty_call_failed",
                    service=service.value,
                    error=failure,
                    attempts=attempts,
                    duration_ms=_ms(started),
                    response_id=response_id,
                )
                raise ThirdPartyResponseTooLarge(config.max_body_bytes, response_id)
            if (
                is_retryable_status(received.status_code)
                and attempts < config.retry.max_attempts
                and await self._wait(
                    config,
                    service,
                    attempts,
                    started,
                    received.headers.get("retry-after"),
                    "status",
                )
            ):
                attempt_log.append({"attempt": attempts, "status_code": received.status_code})
                continue
            break

        self._archive(
            config, service, request, response_id, received, attempts, started, None, attempt_log
        )
        log.info(
            "thirdparty_call_completed",
            service=service.value,
            status_code=received.status_code,
            attempts=attempts,
            duration_ms=_ms(started),
            response_id=response_id,
        )
        return ThirdPartyResult(
            response_id=response_id,
            status_code=received.status_code,
            headers=received.headers,
            body=received.body or b"",
            attempts=attempts,
        )

    async def _wait(
        self,
        config: ServiceConfig,
        service: ThirdPartyService,
        attempt: int,
        started: float,
        retry_after: str | None,
        reason: str,
    ) -> bool:
        """Wait before the next attempt and return True, or return False (without waiting) when
        the wait would end past the service's total time budget: the caller then stops here."""
        delay = backoff_delay(config.retry, attempt, retry_after, self._jitter)
        if time.monotonic() - started + delay > config.retry.total_budget_s:
            log.warning(
                "thirdparty_retry_skipped",
                service=service.value,
                attempt=attempt,
                reason="time_budget",
                delay_ms=round(delay * 1000),
            )
            return False
        log.warning(
            "thirdparty_call_retried",
            service=service.value,
            attempt=attempt,
            reason=reason,
            delay_ms=round(delay * 1000),
        )
        await self._sleep(delay)
        return True

    async def _send_once(self, config: ServiceConfig, request: httpx.Request) -> _Received:
        """One attempt. The body is read in pieces and abandoned at the service's cap."""
        response = await self._client.send(request, stream=True, follow_redirects=False)
        try:
            headers = dict(response.headers)
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > config.max_body_bytes:
                return _Received(response.status_code, headers, None, too_large=True)
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > config.max_body_bytes:
                    return _Received(response.status_code, headers, None, too_large=True)
                chunks.append(chunk)
            return _Received(response.status_code, headers, b"".join(chunks))
        finally:
            await response.aclose()

    def _archive(
        self,
        config: ServiceConfig,
        service: ThirdPartyService,
        request: httpx.Request,
        response_id: str,
        received: _Received | None,
        attempts: int,
        started: float,
        failure: str | None,
        attempt_log: list[dict[str, Any]],
    ) -> None:
        if not config.archive:
            return
        safe_submit(
            self._sink,
            build_record(
                response_id=response_id,
                service=service,
                method=request.method,
                url=str(request.url),
                request_headers=request.headers,
                status_code=received.status_code if received else None,
                response_headers=received.headers if received else None,
                body=received.body if received else None,
                attempts=attempts,
                duration_ms=(time.monotonic() - started) * 1000,
                failure=failure,
                attempt_log=attempt_log,
            ),
        )


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)
