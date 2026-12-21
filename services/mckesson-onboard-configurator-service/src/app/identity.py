"""Who may configure: asked of the user-service, never read from ``onboard.*``.

This service reads and writes the ``config`` schema only. The roles and permissions of a staff
member are the user-service's (ADR-0008): ``GET /users/{uid}/access`` gives their permission codes,
asked on every call made for a person (never cached: a role an administrator removes stops working
at once). A user-service that cannot answer is ``IdentityUnavailable`` (503), never an allow.

Only ids, status codes and the route are logged.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Protocol

import httpx
from mckesson_logging import correlation_headers, get_logger

from app.errors import ApiError

log = get_logger(__name__)


class IdentityUnavailable(ApiError):
    """The user-service could not answer now (unreachable, 5xx, or it refuses this service)."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            503, "identity_unavailable", f"The user service is not available: {reason}"
        )


class UserDirectory(Protocol):
    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        """What the staff member may do now. Empty for a person the service does not know."""
        ...


class UserServiceClient:
    """The HTTP client of the user-service."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    @classmethod
    def from_config(
        cls,
        *,
        base_url: str,
        service_token: str,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> UserServiceClient:
        return cls(
            httpx.AsyncClient(
                base_url=base_url,
                timeout=timeout_seconds,
                transport=transport,
                headers={"x-service-token": service_token},
            )
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(
        self, method: str, path: str, *, route: str = "/users/{uid}/access", **kwargs: Any
    ) -> httpx.Response:
        started = time.perf_counter()
        kwargs["headers"] = {**correlation_headers(), **kwargs.get("headers", {})}
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            log.warning(
                "user_service_call_failed",
                method=method,
                path=route,
                error=type(exc).__name__,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise IdentityUnavailable(f"unreachable ({type(exc).__name__})") from exc
        log.info(
            "user_service_call_completed",
            method=method,
            path=route,
            status_code=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return response

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        response = await self._send("GET", f"/users/{user_uid}/access", route="/users/{uid}/access")
        if response.status_code == 404:
            return frozenset()  # a person the service does not know holds nothing
        if response.status_code != 200:
            log.error("user_service_call_refused", status_code=response.status_code)
            raise IdentityUnavailable(f"HTTP {response.status_code}")  # never an allow
        return frozenset(str(code) for code in response.json().get("permissions", []))


_directory: UserDirectory | None = None


def use(directory: UserDirectory | None) -> None:
    """Set the directory ``needs_any`` asks (None: none)."""
    global _directory
    _directory = directory


def current() -> UserDirectory:
    if _directory is None:
        raise IdentityUnavailable("this service has no USER_SERVICE_URL")
    return _directory
