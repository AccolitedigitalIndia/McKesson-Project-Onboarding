from __future__ import annotations

from mckesson_logging.client_ip import client_ip, trusted_proxy_count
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
    # Clamped to >= 1 by the shared reader: TRUSTED_PROXY_COUNT=0 would make
    # parts[-0] == parts[0] — the leftmost, attacker-controlled XFF entry —
    # silently bypassing the rate limit.
    return trusted_proxy_count()


_proxy_count = _parse_trusted_proxy_count()


def _client_ip(request: Request) -> str:
    # One shared reader (mckesson_logging.client_ip) takes the Nth entry from the
    # right over ALL X-Forwarded-For lines, where N = TRUSTED_PROXY_COUNT. If the
    # header is shorter than expected (misconfiguration or a direct-to-origin
    # request bypassing the proxy chain) or the entry is not an IP address, it
    # falls through to the transport peer rather than returning a spoofable
    # leftmost entry.
    peer = (request.client.host, request.client.port) if request.client else None
    found = client_ip(request.headers, peer, trusted_proxies=_proxy_count)
    if found:
        return found
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


limiter = Limiter(
    key_func=_client_ip,
    default_limits=["100/minute"],
    headers_enabled=True,  # emits X-RateLimit-* and Retry-After on 429
)
