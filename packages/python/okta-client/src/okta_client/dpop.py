"""DPoP (RFC 9449) proof-of-possession for calls from the service app to Okta.

Off unless the token provider is built with ``dpop=True`` (``OKTA_DPOP_ENABLED`` in the
invitation-service). When on, the process generates one ES256 key pair at startup and keeps it in
memory only; the access token Okta issues is bound to it (``token_type: DPoP``, ``cnf.jkt``), and
every Management API call carries a fresh proof signed with that key, so a stolen token is of no
use without the key. The Okta app's "Require Demonstrating Proof of Possession (DPoP) header in
token requests" setting must match.

Nothing here logs a key, a proof or a token.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from urllib.parse import unquote, urlsplit, urlunsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm


class DPoPKey:
    """An in-memory EC P-256 key pair that signs DPoP proofs."""

    def __init__(self) -> None:
        private = ec.generate_private_key(ec.SECP256R1())
        jwk = json.loads(ECAlgorithm.to_jwk(private))
        self._signing_key = private
        self._public_jwk = {k: jwk[k] for k in ("kty", "crv", "x", "y")}

    def proof(
        self,
        *,
        method: str,
        url: str,
        nonce: str | None = None,
        access_token: str | None = None,
    ) -> str:
        """A one-use proof for ``method`` on ``url``.

        ``access_token`` is added as the ``ath`` hash on a resource call (RFC 9449 4.2) and left
        out on the token request. ``nonce`` is the server-provided value, when it asked for one.
        """
        claims: dict[str, object] = {
            "jti": secrets.token_urlsafe(16),
            "htm": method.upper(),
            "htu": _htu(url),
            "iat": int(time.time()),
        }
        if nonce:
            claims["nonce"] = nonce
        if access_token:
            digest = hashlib.sha256(access_token.encode("ascii")).digest()
            claims["ath"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        return jwt.encode(
            claims,
            self._signing_key,
            algorithm="ES256",
            headers={"typ": "dpop+jwt", "jwk": self._public_jwk},
        )


def _htu(url: str) -> str:
    # RFC 9449 4.2: the target URI without query and fragment. The path is signed decoded: Okta
    # compares ``htu`` with the decoded path and answers 400 invalid_dpop_proof when it holds a
    # percent-encoded character, as a login read does (`a%40b.com`, signed as `a@b.com`).
    # Suspected cause of MPL-1057 (reads by login 400 on dev and QA): not proven. One probe run
    # against a real org refused ``%40`` here; later runs accepted every form.
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, unquote(parts.path), "", ""))
