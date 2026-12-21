"""One call to another service: the key, the correlation id, the log line, the error mapping."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from mckesson_logging import correlation_headers, get_logger

from app.clients.errors import ServiceUnavailable, to_api_error

log = get_logger(__name__)
SYSTEM_ACTOR = "ffffffff-ffff-ffff-ffff-ffffffffffff"  # who the runner acts as (SYSTEM_USER_UID)


# a service answering these says something about the runner's own setup, not about the event
_OUR_FAULT = frozenset({401, 403, 408, 425, 429})
# of those (and a 404 with no error code), the ones that say our setup is wrong, not the network
_MISCONFIGURED = frozenset({401, 403, 404})


def _error_code(response: httpx.Response) -> str | None:
    """The ``code`` of a service's error body, if it has one."""
    try:
        body = response.json()
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None


class ServiceClient:
    """Base of the clients. ``http`` is an ``httpx.AsyncClient`` (tests pass one on a mock
    transport); the base URL and key are set on it by the caller that builds it."""

    service = "service"

    def __init__(self, base_url: str, token: str, http: httpx.AsyncClient | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0))
        # the whole call, not each phase: a service that drips bytes is cut off too
        self.total_timeout = 10.0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call_required(
        self, name: str, method: str, path: str, *, json: dict[str, Any] | None = None
    ) -> httpx.Response:
        """``_call`` for a route that has no allowed 404: always a response."""
        response = await self._call(name, method, path, json=json)
        if response is None:  # unreachable without ok_404; never an assert (python -O drops it)
            raise ServiceUnavailable(self.service, f"{name}: no response")
        return response

    async def _call(
        self,
        name: str,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        ok_404: bool = False,
    ) -> httpx.Response | None:
        """The response of a 2xx (or None for a 404 the caller allows). A 4xx raises ``ApiError``
        with the service's code; a 5xx, timeout or connection error raises ``ServiceUnavailable``.
        Logs ``service_call_done`` with the route name and status, never a body."""
        headers = {
            "x-service-token": self._token,
            "x-actor-uid": SYSTEM_ACTOR,
            **correlation_headers(),
        }
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self.total_timeout):
                response = await self._http.request(
                    method, f"{self._base_url}{path}", json=json, headers=headers
                )
        except TimeoutError:
            self._log(name, "unavailable", None, started)
            raise ServiceUnavailable(self.service, "timeout") from None
        except httpx.HTTPError as exc:
            self._log(name, "unavailable", None, started)
            raise ServiceUnavailable(self.service, type(exc).__name__) from None
        if response.status_code >= 500:
            self._log(name, "unavailable", response.status_code, started)
            raise ServiceUnavailable(self.service, f"status {response.status_code}")
        if response.status_code == 404 and ok_404 and _error_code(response) == "case_not_found":
            self._log(name, "not_found", 404, started)
            return None
        if response.status_code in _OUR_FAULT or (
            response.status_code == 404 and _error_code(response) is None
        ):
            # our token is wrong, we are not allowed, or the route is not there (a wrong base
            # URL): the sender did nothing wrong, so it is an outage, not a refusal to relay
            self._log(name, "misconfigured", response.status_code, started)
            log.error(
                "service_call_misconfigured",
                service=self.service,
                route=name,
                status_code=response.status_code,
            )
            raise ServiceUnavailable(
                self.service,
                f"status {response.status_code}",
                misconfigured=response.status_code in _MISCONFIGURED,
            )
        if response.status_code >= 400:
            self._log(name, "refused", response.status_code, started)
            raise to_api_error(response)
        self._log(name, "ok", response.status_code, started)
        return response

    def _log(self, name: str, outcome: str, status: int | None, started: float) -> None:
        log.info(
            "service_call_done",
            service=self.service,
            route=name,
            outcome=outcome,
            status_code=status,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
