"""Read an Okta access token: who signed in, and which groups they hold.

The token is verified before anything in it is believed: signature (RS256 or ES256 only;
``alg=none`` and shared-secret algorithms are refused), issuer, audience, expiry, and the claims the
sign-in needs. Any failure raises :class:`InvalidOktaToken` with no reason, so a caller cannot leak
which check failed. The token, the email and the groups are never logged.

Settings (environment): ``OIDC_JWKS_URL``, ``OIDC_ISSUER``, ``OIDC_AUDIENCE`` (required unless
``ENVIRONMENT=local``), ``OIDC_CLIENT_IDS`` (optional, comma separated: only tokens issued to these
Okta clients are accepted), ``AUTH_GROUPS_CLAIM`` (default ``groups``), ``AUTH_EMAIL_CLAIM``
(default ``email``). The email is optional: a default Okta access token does not carry one, and
access is decided by the user row, never by the token.

The key fetch blocks. In async code call :meth:`OktaTokenReader.read_async`.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import jwt
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError
from mckesson_logging import get_logger

from session_core.errors import AuthConfigError, InvalidOktaToken, OktaUnavailable

log = get_logger(__name__)

ALLOWED_ALGORITHMS = ["RS256", "ES256"]
LEEWAY_SECONDS = 30
_JWKS_TIMEOUT_SECONDS = 5
_UNKNOWN_KID_TTL_SECONDS = 60
_UNKNOWN_KID_MAX = 1024


@dataclass(frozen=True)
class OktaClaims:
    """The verified sign-in. Holds no token: it must never end up in a log or a response."""

    subject: str
    idp_user_id: str
    issuer: str
    email: str | None
    groups: frozenset[str]
    session_id: str | None
    # False when the token has no `uid` claim and idp_user_id fell back to `sub` (which may be a
    # login name, or the client id of a client-credentials token): do not bind users to it.
    has_uid: bool = True


@dataclass(frozen=True)
class OktaSettings:
    jwks_url: str
    issuer: str
    audience: str | None
    groups_claim: str = "groups"
    email_claim: str = "email"
    client_ids: frozenset[str] = field(default_factory=frozenset)
    # Only for a local environment: accept tokens whatever their audience.
    allow_missing_audience: bool = False

    def __post_init__(self) -> None:
        if not self.audience and not self.allow_missing_audience:
            raise AuthConfigError("OIDC_AUDIENCE is required outside a local environment")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> OktaSettings:
        env = os.environ if environ is None else environ

        def read(name: str) -> str:
            return env.get(name, "").strip()

        if not read("OIDC_JWKS_URL"):
            raise AuthConfigError("OIDC_JWKS_URL is required")
        if not read("OIDC_ISSUER"):
            raise AuthConfigError("OIDC_ISSUER is required")
        local = (read("ENVIRONMENT") or "production").lower() == "local"
        return cls(
            jwks_url=read("OIDC_JWKS_URL"),
            issuer=read("OIDC_ISSUER"),
            audience=read("OIDC_AUDIENCE") or None,
            allow_missing_audience=local,
            groups_claim=read("AUTH_GROUPS_CLAIM") or "groups",
            email_claim=read("AUTH_EMAIL_CLAIM") or "email",
            client_ids=frozenset(
                c.strip() for c in read("OIDC_CLIENT_IDS").split(",") if c.strip()
            ),
        )


class JwksKeys:
    """Finds the signing key for a token in the identity provider's key set.

    ``PyJWKClient`` caches the key set. On top of that, a key id found to be unknown is remembered
    for a minute (the oldest entries drop out first), so a client sending random key ids cannot make
    every request fetch the key set. An outage is not remembered: the next request may succeed. The
    memory is shared by threads without a lock; the worst race is a repeated fetch.
    """

    def __init__(self, url: str, client_factory: Callable[[str], Any] | None = None) -> None:
        self._url = url
        self._factory = client_factory or (
            lambda u: PyJWKClient(
                u, cache_jwk_set=True, lifespan=300, timeout=_JWKS_TIMEOUT_SECONDS
            )
        )
        self._client: Any = None
        self._unknown: OrderedDict[str, float] = OrderedDict()

    def resolve(self, token: str) -> Any:
        kid = str(jwt.get_unverified_header(token).get("kid", ""))
        now = time.monotonic()
        seen = self._unknown.get(kid)
        if seen is not None and now - seen < _UNKNOWN_KID_TTL_SECONDS:
            raise PyJWKClientError("unknown signing key")
        if self._client is None:
            self._client = self._factory(self._url)
        started = time.monotonic()
        try:
            key = self._client.get_signing_key_from_jwt(token).key
        except PyJWKClientConnectionError:
            log.warning("jwks_fetch_failed", duration_ms=_ms(started), outcome="unreachable")
            raise
        except PyJWKClientError:
            log.warning("jwks_key_not_found", duration_ms=_ms(started))
            self._unknown[kid] = now
            self._unknown.move_to_end(kid)
            while len(self._unknown) > _UNKNOWN_KID_MAX:
                self._unknown.popitem(last=False)
            raise
        return key


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def _groups(payload: dict[str, Any], claim: str) -> frozenset[str]:
    raw = payload.get(claim)
    if raw is None:
        return frozenset()
    if isinstance(raw, str):  # "a,b" or "a" is tolerated
        return frozenset(g.strip() for g in raw.split(",") if g.strip())
    if isinstance(raw, list) and all(isinstance(g, str) for g in raw):
        return frozenset(g.strip() for g in raw if g.strip())
    raise ValueError("groups claim has an unsupported shape")


class OktaTokenReader:
    def __init__(
        self,
        settings: OktaSettings,
        key_resolver: Callable[[str], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._resolve = key_resolver or JwksKeys(settings.jwks_url).resolve
        if not settings.audience:
            log.warning("okta_audience_not_checked")  # only acceptable with ENVIRONMENT=local
        if not settings.client_ids:
            log.warning("okta_client_not_pinned")  # set OIDC_CLIENT_IDS to accept one client only

    async def read_async(self, access_token: str) -> OktaClaims:
        """:meth:`read` on a worker thread, so the key fetch does not block the event loop."""
        return await asyncio.to_thread(self.read, access_token)

    def read(self, access_token: str) -> OktaClaims:
        settings = self._settings
        required = ["exp", "iss", "sub"] + (["aud"] if settings.audience else [])
        try:
            try:
                key = self._resolve(access_token)
            except (PyJWKClientConnectionError, OSError) as exc:
                # Okta is unreachable: that is an outage to retry, not an invalid token.
                log.error("okta_keys_unavailable", error=type(exc).__name__)
                raise OktaUnavailable("the key set could not be fetched") from None
            payload = jwt.decode(
                access_token,
                key,
                algorithms=ALLOWED_ALGORITHMS,
                issuer=settings.issuer,
                audience=settings.audience,
                leeway=LEEWAY_SECONDS,
                options={"require": required, "verify_aud": bool(settings.audience)},
            )
            subject = payload.get("sub")
            if not isinstance(subject, str) or not subject:
                raise ValueError("missing subject")
            if settings.client_ids and payload.get("cid") not in settings.client_ids:
                raise ValueError("token was issued to another client")
            email = payload.get(settings.email_claim)
            uid, sid = payload.get("uid"), payload.get("sid")
            return OktaClaims(
                subject=subject,
                idp_user_id=uid if isinstance(uid, str) and uid else subject,
                issuer=str(payload["iss"]),
                email=email.strip() if isinstance(email, str) and email.strip() else None,
                groups=_groups(payload, settings.groups_claim),
                session_id=sid if isinstance(sid, str) and sid else None,
                has_uid=isinstance(uid, str) and bool(uid),
            )
        except (InvalidTokenError, PyJWKClientError, OSError, ValueError, TypeError) as exc:
            log.warning("okta_token_rejected", error=type(exc).__name__)
            raise InvalidOktaToken("invalid token") from None
