"""Archive every outbound HTTP call to chosen hosts, with no change to the code that makes it.

`install_exchange_capture(sink, hosts=...)` wraps `httpx.AsyncClient.send` and `httpx.Client.send`
once, for the whole process. After that, any call to a host that matches `hosts` is copied (masked,
see `exchange_archive.build_record`) to the sink, whichever client or package made it: the Users
API client, the OAuth token provider, or an API client added next year. Nothing has to be passed
in. To archive another API, add its host to the list; no code changes.

What is covered: anything that goes through `httpx` in this process (each attempt, so each retry is
its own record; an unreachable host is recorded with a `failure`). Not covered: other HTTP
libraries (`requests`, `aiohttp`), and calls the browser makes to Okta itself.
Only the final hop of a followed redirect is recorded. A streamed response is recorded without its
body (it is not read, so the caller's stream is left alone).

`record_exchange` skips a request already captured here, so a client that was also given an
explicit sink (`OktaUsersApiClient(exchange_sink=...)`) does not store each call twice.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

import httpx
import structlog

from okta_client.exchange_archive import CAPTURED_KEY, ExchangeSink, record_exchange

log = structlog.get_logger(__name__)

# Hosts archived unless told otherwise: Okta's own domains. A custom domain, the org URL or any
# other API is added by the caller (a setting), never in code.
DEFAULT_HOST_PATTERNS: tuple[str, ...] = ("*.okta.com", "*.oktapreview.com", "*.okta-emea.com")


@dataclass(frozen=True)
class _Capture:
    sink: ExchangeSink
    patterns: tuple[str, ...]

    def matches(self, host: str) -> bool:
        host = host.lower()
        return any(fnmatchcase(host, p) for p in self.patterns)


_capture: _Capture | None = None
_originals: dict[str, Any] = {}


def parse_host_patterns(value: str | None) -> list[str]:
    """`"a.com, *.b.com"` -> `["a.com", "*.b.com"]` (lower-cased, blanks dropped)."""
    return [p.strip().lower() for p in (value or "").split(",") if p.strip()]


def _wanted(request: httpx.Request) -> _Capture | None:
    state = _capture
    if state is None or request.extensions.get(CAPTURED_KEY):
        return None
    return state if state.matches(request.url.host) else None


def _async_send(
    original: Callable[..., Awaitable[httpx.Response]],
) -> Callable[..., Awaitable[httpx.Response]]:
    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: Any
    ) -> httpx.Response:
        state = _wanted(request)
        if state is None:
            return await original(self, request, **kwargs)
        started = time.perf_counter()
        try:
            response = await original(self, request, **kwargs)
        except Exception as exc:
            _record(state, request, None, started, failure=type(exc).__name__)
            raise
        _record(state, request, response, started)
        return response

    return send


def _sync_send(original: Callable[..., httpx.Response]) -> Callable[..., httpx.Response]:
    def send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        state = _wanted(request)
        if state is None:
            return original(self, request, **kwargs)
        started = time.perf_counter()
        try:
            response = original(self, request, **kwargs)
        except Exception as exc:
            _record(state, request, None, started, failure=type(exc).__name__)
            raise
        _record(state, request, response, started)
        return response

    return send


def _record(
    state: _Capture,
    request: httpx.Request,
    response: httpx.Response | None,
    started: float,
    *,
    failure: str | None = None,
) -> None:
    request.extensions[CAPTURED_KEY] = True
    record_exchange(
        state.sink,
        request,
        response,
        duration_ms=(time.perf_counter() - started) * 1000,
        failure=failure,
        force=True,
    )


def install_exchange_capture(sink: ExchangeSink, *, hosts: Iterable[str]) -> None:
    """Start archiving calls to `hosts` (fnmatch patterns such as `*.okta.com`) to `sink`.

    Safe to call again: the sink and hosts are replaced, `httpx` is wrapped only once. Call
    `uninstall_exchange_capture()` at shutdown.
    """
    global _capture
    patterns = tuple(dict.fromkeys(h.strip().lower() for h in hosts if h.strip()))
    _capture = _Capture(sink=sink, patterns=patterns)
    if not _originals:
        _originals["async"] = httpx.AsyncClient.send
        _originals["sync"] = httpx.Client.send
        httpx.AsyncClient.send = _async_send(_originals["async"])  # type: ignore[method-assign,assignment]
        httpx.Client.send = _sync_send(_originals["sync"])  # type: ignore[method-assign]
    log.info("exchange_capture_installed", host_count=len(patterns), hosts=list(patterns))


def uninstall_exchange_capture() -> None:
    """Stop archiving and restore `httpx`. Does nothing if it was never installed."""
    global _capture
    _capture = None
    if _originals:
        httpx.AsyncClient.send = _originals.pop("async")  # type: ignore[method-assign]
        httpx.Client.send = _originals.pop("sync")  # type: ignore[method-assign]
        log.info("exchange_capture_removed")
