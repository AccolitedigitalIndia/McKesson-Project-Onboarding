"""Service tokens: how bff-internal tells a service who is calling.

A service token is a short-lived JWT signed with ES256. It carries only ids, never roles or
permissions (the service looks those up on every call):

====  ==========================================================================
iss   the issuer (``bff-internal``)
aud   the one service the token is for
sub   the user's uid
sid   the session's uid (the service loads the session and refuses an ended one)
tenants  the uids of the tenants the user belongs to (the service checks the tenant it acts on)
iat, exp, jti  issued at, expiry (60 s by default, never more than 300 s), unique id
====  ==========================================================================

The private key stays with the issuer. Verifiers hold only public keys, by key id (``kid``), so
a key can be rotated by publishing the new public key before the issuer starts signing with it.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from mckesson_logging import get_logger

from session_core.errors import AuthConfigError, InvalidServiceToken, TooManyTenants
from session_core.policy import MAX_SERVICE_TOKEN_TTL_SECONDS, SessionPolicy

log = get_logger(__name__)

ALGORITHM = "ES256"
TOKEN_TYPE = "svc+jwt"  # the JWT "typ" header: an Okta token cannot pass as a service token
LEEWAY_SECONDS = 5
_JTI = re.compile(r"[0-9a-f]{32}")  # what the issuer makes: uuid4().hex
_REQUIRED = ["iss", "aud", "sub", "sid", "exp", "iat", "jti", "tenants"]


@dataclass(frozen=True)
class ServiceClaims:
    user_uid: uuid.UUID
    session_uid: uuid.UUID
    tenant_uids: frozenset[uuid.UUID]
    jti: str
    expires_at: datetime


class KeySet:
    """The issuer's signing key and its key id."""

    def __init__(self, kid: str, private_key: ec.EllipticCurvePrivateKey) -> None:
        self.kid = kid
        self._private_key = private_key

    @classmethod
    def from_pem(cls, private_pem: str, kid: str) -> KeySet:
        try:
            key = serialization.load_pem_private_key(private_pem.encode(), password=None)
        except (ValueError, TypeError):
            raise AuthConfigError("the service token signing key is not a valid PEM key") from None
        if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
            raise AuthConfigError("the service token signing key must be an EC P-256 private key")
        return cls(kid, key)

    def sign(self, payload: dict[str, Any]) -> str:
        return jwt.encode(
            payload,
            self._private_key,
            algorithm=ALGORITHM,
            headers={"kid": self.kid, "typ": TOKEN_TYPE},
        )


class ServiceTokenIssuer:
    def __init__(self, keys: KeySet, issuer: str, policy: SessionPolicy) -> None:
        self._keys = keys
        self._issuer = issuer
        self._policy = policy

    def mint(
        self,
        user_uid: uuid.UUID,
        session_uid: uuid.UUID,
        audience: str,
        tenant_uids: Iterable[uuid.UUID] = (),
        now: datetime | None = None,
    ) -> str:
        tenants = sorted({str(t) for t in tenant_uids})
        if len(tenants) > self._policy.max_tenants:
            raise TooManyTenants(f"more than {self._policy.max_tenants} tenants")
        if now is not None and now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        issued = now or datetime.now(UTC)
        return self._keys.sign(
            {
                "iss": self._issuer,
                "aud": audience,
                "sub": str(user_uid),
                "sid": str(session_uid),
                "tenants": tenants,
                "iat": int(issued.timestamp()),
                "exp": int((issued + self._policy.service_token_ttl).timestamp()),
                "jti": uuid.uuid4().hex,
            }
        )


class ServiceTokenVerifier:
    def __init__(self, public_pems: Mapping[str, str], issuer: str, audience: str) -> None:
        self._public_pems = dict(public_pems)
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> ServiceClaims:
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (
                header.get("alg") != ALGORITHM
                or header.get("typ") != TOKEN_TYPE
                or kid not in self._public_pems
            ):
                raise InvalidServiceToken("invalid service token")
            payload = jwt.decode(
                token,
                self._public_pems[kid],
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                audience=self._audience,
                leeway=LEEWAY_SECONDS,
                options={"require": _REQUIRED},
            )
            issued, expires = int(payload["iat"]), int(payload["exp"])
            if expires - issued > MAX_SERVICE_TOKEN_TTL_SECONDS:
                raise InvalidServiceToken("invalid service token")
            if not _JTI.fullmatch(str(payload["jti"])):
                raise InvalidServiceToken("invalid service token")
            tenants = payload["tenants"]
            if not isinstance(tenants, list) or not all(isinstance(t, str) for t in tenants):
                raise InvalidServiceToken("invalid service token")
            return ServiceClaims(
                user_uid=uuid.UUID(payload["sub"]),
                session_uid=uuid.UUID(payload["sid"]),
                tenant_uids=frozenset(uuid.UUID(t) for t in tenants),
                jti=str(payload["jti"]),
                expires_at=datetime.fromtimestamp(expires, UTC),
            )
        except InvalidServiceToken:
            raise
        except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
            log.warning("service_token_rejected", error=type(exc).__name__)
            raise InvalidServiceToken("invalid service token") from None


__all__ = [
    "ALGORITHM",
    "KeySet",
    "ServiceClaims",
    "ServiceTokenIssuer",
    "ServiceTokenVerifier",
]
