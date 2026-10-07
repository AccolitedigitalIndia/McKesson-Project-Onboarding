from __future__ import annotations

import os

from slowapi import Limiter
from starlette.requests import Request


# Per-client rate limiter.
#
# Keying: read the Nth-from-right X-Forwarded-For entry, where N is the
# number of trusted proxies between the internet and this process.
# Container Apps' Envoy ingress appends the real TCP peer IP to the
# header on each hop without stripping whatever the client already sent,
# so the rightmost entry is the one Envoy wrote and cannot be spoofed by
# the client. The leftmost entries are whatever the client chose to send;
# a naive leftmost key lets an attacker rotate fake IPs every request
# and bypass the limit.
#
# TOPOLOGY ASSUMPTION (controlled by TRUSTED_PROXY_COUNT env var,
# default 1): the default assumes Envoy is the ONLY proxy in front of
# this container. If Azure Front Door, Application Gateway, or any
# other proxy is later put in front of Container Apps (e.g. to close
# F-03 from the security review — ingress hardening before L1 routes
# land), bump TRUSTED_PROXY_COUNT to include each additional hop.
# Getting this wrong silently degrades to a per-edge-node bucket
# shared by every caller. Don't skip this review — symptoms of a stale
# key_func are invisible until your rate limit stops firing.
#
# slowapi's builtin key funcs don't work for us either: get_remote_address
# reads request.client.host, which is only correct if uvicorn's
# ProxyHeadersMiddleware is wired — and get_ipaddr looks the header up as
# "X_FORWARDED_FOR" (underscores), which Starlette's case-insensitive
# header store won't match. A small bespoke key function is more robust.
#
# Storage is in-memory (default slowapi backend) — coherent while Container
# App runs at min=max=1 replica; horizontal scaling will require Redis.
# Counters reset when a revision is replaced, so a mid-attack redeploy
# gives the attacker a fresh bucket. Acceptable for PoC.
def _parse_trusted_proxy_count() -> int:
    # Clamp to >= 1. TRUSTED_PROXY_COUNT=0 would make parts[-0] == parts[0]
    # below — i.e. the leftmost, attacker-controlled XFF entry — silently
    # bypassing the rate limit.
    return max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))


_proxy_count = _parse_trusted_proxy_count()


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        # Take the Nth entry from the right, where N = TRUSTED_PROXY_COUNT.
        # If the header is shorter than expected (misconfiguration or a
        # direct-to-origin request bypassing the proxy chain), fall
        # through to request.client.host rather than silently returning
        # a spoofable leftmost entry.
        if len(parts) >= _proxy_count:
            return parts[-_proxy_count]
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


limiter = Limiter(
    key_func=_client_ip,
    default_limits=["100/minute"],
    headers_enabled=True,  # emits X-RateLimit-* and Retry-After on 429
)
