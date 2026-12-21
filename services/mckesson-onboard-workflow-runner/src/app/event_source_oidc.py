"""The event door accepts an OAuth 2.0 access token from the ingest process (client credentials).

The ingest process (``app.ingest``) is the ``event-source`` caller. It gets a token from the
identity provider's token endpoint and sends ``Authorization: Bearer <jwt>``. This module checks
that token: the signature against the provider's JWKS, the issuer, the audience, the expiry, and
that it was issued to the one configured client (``cid`` or ``azp``). A token that passes is the
``event-source`` caller; nothing else is read from it. The static ``X-Service-Token`` stays for
every other caller (and for ``event-source`` when no OIDC is configured).

Configuration (all four together, or none): ``EVENT_SOURCE_OIDC_JWKS_URL``,
``EVENT_SOURCE_OIDC_ISSUER``, ``EVENT_SOURCE_OIDC_AUDIENCE``, ``EVENT_SOURCE_OIDC_CLIENT_ID``.
No token, key or claim value is logged.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass

import jwt
from jwt import PyJWKClient
from mckesson_logging import get_logger

log = get_logger(__name__)

# RS256 is the OIDC baseline, ES256 is preferred by newer providers. HS256 is excluded on purpose:
# JWKS distributes public keys, so a symmetric algorithm has no place here.
ALGORITHMS = ["RS256", "ES256"]
LEEWAY_SECONDS = 60
_ENV = "EVENT_SOURCE_OIDC_"


@dataclass(frozen=True)
class EventSourceOidc:
    jwks_url: str
    issuer: str
    audience: str
    client_id: str

    def __post_init__(self) -> None:
        if not self.jwks_url.startswith("https://"):
            raise ValueError("EVENT_SOURCE_OIDC_JWKS_URL must be https")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> EventSourceOidc | None:
        """The settings, or None when none are set. A partial set is an error (names only)."""
        values = env if env is not None else os.environ
        names = ("JWKS_URL", "ISSUER", "AUDIENCE", "CLIENT_ID")
        found = {n: values.get(_ENV + n, "").strip() for n in names}
        if not any(found.values()):
            return None
        missing = [_ENV + n for n, v in found.items() if not v]
        if missing:
            raise ValueError(f"{', '.join(missing)} must be set with the other EVENT_SOURCE_OIDC_*")
        return cls(found["JWKS_URL"], found["ISSUER"], found["AUDIENCE"], found["CLIENT_ID"])


_clients: dict[str, PyJWKClient] = {}


def _verify(config: EventSourceOidc, token: str) -> None:
    client = _clients.setdefault(config.jwks_url, PyJWKClient(config.jwks_url))
    key = client.get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=ALGORITHMS,
        audience=config.audience,
        issuer=config.issuer,
        leeway=LEEWAY_SECONDS,
        options={"require": ["exp", "iss", "aud"]},
    )
    if config.client_id not in (claims.get("cid"), claims.get("azp"), claims.get("client_id")):
        raise jwt.InvalidTokenError("not issued to the configured client")


async def is_event_source_token(config: EventSourceOidc, token: str) -> bool:
    """True when ``token`` is a valid access token of the configured client. The key fetch is
    blocking network I/O, so it runs in a thread."""
    try:
        await asyncio.to_thread(_verify, config, token)
    except (jwt.PyJWTError, OSError) as exc:
        # the reason is a class name only: the exception text can carry claim values
        log.warning("event_source_token_rejected", error_type=type(exc).__name__)
        return False
    return True
