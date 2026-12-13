"""HTTP client for the internal services (rule service, fact catalog service).

Standard library only; the blocking call runs in a worker thread so the event loop is free.
"""

from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

from mckesson_logging import get_logger

from .context import Actor
from .errors import BackendError, BackendUnavailable

log = get_logger(__name__)


class Backend(Protocol):
    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        actor: Actor | None = None,
    ) -> Any: ...


class ServiceClient:
    def __init__(
        self, base_url: str, timeout_s: float = 10.0, name: str = "service", service_key: str = ""
    ):
        self.base, self.timeout, self.name = base_url.rstrip("/"), timeout_s, name
        # This server's own credential for the service (X-Service-Token). Without it no call is
        # made: the service would refuse it, and an unauthenticated call is never sent.
        self._key = service_key

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        actor: Actor | None = None,
    ) -> Any:
        return await asyncio.to_thread(self._request, method, path, params, body, actor)

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None,
        body: dict[str, Any] | None,
        actor: Actor | None,
    ) -> Any:
        if not self._key:
            log.error("outbound_refused", service=self.name, reason="service_key_unset")
            raise BackendError(
                503, "service_key_unset", f"This server has no key for the {self.name}."
            )
        url = self.base + path
        query = {k: v for k, v in (params or {}).items() if v is not None}
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        req.add_header("X-Service-Token", self._key)
        if actor is not None:  # who the change is made as: a user uid, never a role
            req.add_header("X-Actor-Uid", str(actor.uid))
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                result = json.loads(raw) if raw else None
            log.info(
                "outbound_call_completed",
                service=self.name,
                method=method,
                status=200,
                duration_ms=_ms(started),
            )
            return result
        except urllib.error.HTTPError as e:  # before URLError: it is a subclass
            log.warning(
                "outbound_call_failed",
                service=self.name,
                method=method,
                status=e.code,
                duration_ms=_ms(started),
            )
            raise _http_error(e) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            log.error(
                "outbound_call_failed",
                service=self.name,
                method=method,
                reason="unreachable",
                duration_ms=_ms(started),
            )
            raise BackendUnavailable(
                f"The {self.name} is not reachable at {self.base}. Check that it is running."
            ) from None


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def _http_error(e: urllib.error.HTTPError) -> BackendError:
    try:
        data = json.loads(e.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return BackendError(e.code, "error", f"The service answered HTTP {e.code}.")
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return BackendError(
            e.code,
            err.get("code", "error"),
            err.get("message") or f"HTTP {e.code}",
            err.get("issues") or [],
        )
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, list):  # FastAPI request validation
        msg = "; ".join(
            f"{'.'.join(str(p) for p in d.get('loc', [])[1:])}: {d.get('msg')}"
            for d in detail
            if isinstance(d, dict)
        )
        return BackendError(e.code, "invalid_request", f"Invalid request: {msg}")
    return BackendError(e.code, "error", str(detail or f"HTTP {e.code}"))
