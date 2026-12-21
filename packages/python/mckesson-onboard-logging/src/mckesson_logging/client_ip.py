"""The caller's address, for the log line of a refused request (ADR-0005).

A request refused before sign-in cannot be linked to a user, so the address is what the log can
say about it. The rule is the rate limiter's: take the Nth entry from the right of
``X-Forwarded-For``, where N is the number of trusted proxies in front of this process
(``TRUSTED_PROXY_COUNT``, default 1). The entries to its left are whatever the client chose to
send, so they are never taken. A header shorter than N, or an entry that is not an IP address,
falls back to the connection's own peer. Only a valid IP address is ever returned: free text from
a header cannot reach the log.

A client may send ``X-Forwarded-For`` more than once, and a proxy appends to the **last** line, so
every line is joined (in order) before the entries are counted from the right: reading only the
first line would let the client choose the address. The value is trustworthy only when
``TRUSTED_PROXY_COUNT`` equals the number of proxies actually in front of this process; with no
proxy in front, a direct caller can write the entry that is taken, so the address is unverified.
The rate limiter (``app.limiter``) uses this same function, so the two cannot drift.
"""

from __future__ import annotations

import ipaddress
import os

from starlette.datastructures import Headers


def trusted_proxy_count() -> int:
    """`TRUSTED_PROXY_COUNT`, at least 1. A 0 would make "the Nth from the right" the leftmost
    entry, which the client controls, so 0, a negative number and a non-number all give 1."""
    try:
        return max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
    except ValueError:
        return 1


def _valid(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(
    headers: Headers, peer: tuple[str, int] | None, *, trusted_proxies: int | None = None
) -> str | None:
    """The caller's IP address, or None when none is known (never a made-up one)."""
    hops = trusted_proxy_count() if trusted_proxies is None else max(1, trusted_proxies)
    forwarded = ",".join(headers.getlist("x-forwarded-for"))
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= hops:
            address = _valid(parts[-hops])
            if address:
                return address
    return _valid(peer[0]) if peer else None
