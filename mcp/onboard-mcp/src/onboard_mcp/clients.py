"""HTTP client for the internal services (rule service, fact catalog service).

Standard library only; the blocking call runs in a worker thread so the event loop is free.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

from .context import Actor
from .errors import BackendError, BackendUnavailable


class Backend(Protocol):
    async def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                      body: dict[str, Any] | None = None, actor: Actor | None = None) -> Any: ...


class ServiceClient:
    def __init__(self, base_url: str, timeout_s: float = 10.0, name: str = "service"):
        self.base, self.timeout, self.name = base_url.rstrip("/"), timeout_s, name

    async def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                      body: dict[str, Any] | None = None, actor: Actor | None = None) -> Any:
        return await asyncio.to_thread(self._request, method, path, params, body, actor)

    def _request(self, method: str, path: str, params: dict[str, Any] | None,
                 body: dict[str, Any] | None, actor: Actor | None) -> Any:
        url = self.base + path
        query = {k: v for k, v in (params or {}).items() if v is not None}
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if actor is not None:
            req.add_header("X-Actor", actor.name)
            req.add_header("X-Actor-Role", actor.role)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:  # before URLError: it is a subclass
            raise _http_error(e) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise BackendUnavailable(
                f"The {self.name} is not reachable at {self.base}. Check that it is running."
            ) from None


def _http_error(e: urllib.error.HTTPError) -> BackendError:
    try:
        data = json.loads(e.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return BackendError(e.code, "error", f"The service answered HTTP {e.code}.")
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return BackendError(e.code, err.get("code", "error"),
                            err.get("message") or f"HTTP {e.code}", err.get("issues") or [])
    detail = data.get("detail") if isinstance(data, dict) else None
    if isinstance(detail, list):  # FastAPI request validation
        msg = "; ".join(f"{'.'.join(str(p) for p in d.get('loc', [])[1:])}: {d.get('msg')}"
                        for d in detail if isinstance(d, dict))
        return BackendError(e.code, "invalid_request", f"Invalid request: {msg}")
    return BackendError(e.code, "error", str(detail or f"HTTP {e.code}"))
