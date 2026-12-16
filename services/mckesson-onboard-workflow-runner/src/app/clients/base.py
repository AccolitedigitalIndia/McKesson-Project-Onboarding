"""One call to another service: the key, the correlation id, the log line, the error mapping."""

from __future__ import annotations

import time
from typing import Any

import httpx
from mckesson_logging import correlation_headers, get_logger

from app.clients.errors import ServiceUnavailable, to_api_error

log = get_logger(__name__)
SYSTEM_ACTOR = "ffffffff-ffff-ffff-ffff-ffffffffffff"  # who the runner acts as (SYSTEM_USER_UID)


class ServiceClient:
    """Base of the clients. ``http`` is an ``httpx.AsyncClient`` (tests pass one on a mock
    transport); the base URL and key are set on it by the caller that builds it."""

    service = "service"

    def __init__(self, base_url: str, token: str, http: httpx.AsyncClient | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0))

    async def aclose(self) -> None:
        await self._http.aclose()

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
            response = await self._http.request(
                method, f"{self._base_url}{path}", json=json, headers=headers
            )
        except httpx.HTTPError as exc:
            self._log(name, "unavailable", None, started)
            raise ServiceUnavailable(self.service, type(exc).__name__) from None
        if response.status_code >= 500:
            self._log(name, "unavailable", response.status_code, started)
            raise ServiceUnavailable(self.service, f"status {response.status_code}")
        if response.status_code == 404 and ok_404:
            self._log(name, "not_found", 404, started)
            return None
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
