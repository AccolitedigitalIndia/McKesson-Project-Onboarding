"""DPoP (RFC 9449) proof-of-possession helpers for calls to Okta's token endpoint.

Off unless `OKTA_DPOP_ENABLED=true`. When on, each login gets its own ES256 key
pair; the private JWK lives only in the server-side session, so Okta issues
sender-constrained tokens (`token_type: DPoP`, `cnf.jkt`) bound to that key.
The key must be the same for the code exchange and every later refresh.
"""

from __future__ import annotations

import json
import secrets
import time
from urllib.parse import urlsplit, urlunsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

DPoPKey = dict[str, object]  # private EC P-256 JWK, kept server-side only


def generate_key() -> DPoPKey:
    private = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(ECAlgorithm.to_jwk(private))
    return {k: v for k, v in jwk.items() if isinstance(k, str)}


def _public(key: DPoPKey) -> dict[str, object]:
    return {k: key[k] for k in ("kty", "crv", "x", "y")}


def _htu(url: str) -> str:
    # RFC 9449 4.2: the target URI without query and fragment.
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def make_proof(key: DPoPKey, *, method: str, url: str, nonce: str | None = None) -> str:
    claims: dict[str, object] = {
        "jti": secrets.token_urlsafe(16),
        "htm": method.upper(),
        "htu": _htu(url),
        "iat": int(time.time()),
    }
    if nonce:
        claims["nonce"] = nonce
    private = ECAlgorithm.from_jwk(json.dumps(key))
    return jwt.encode(
        claims,
        private,  # type: ignore[arg-type]
        algorithm="ES256",
        headers={"typ": "dpop+jwt", "jwk": _public(key)},
    )
