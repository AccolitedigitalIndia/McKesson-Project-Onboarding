"""Demo helper for MPL-351 AC5: a local identity provider's keys, and tokens for it, good and bad.

Lets you call the customer API in PRODUCTION mode, where it verifies tokens against a key set, and
try every kind of bad token a script could send. Not part of the product; for testing by hand.

    python authkit.py init                  # create a key pair and the key set (JWKS)
    python authkit.py serve                 # serve the key set on http://127.0.0.1:9000/jwks.json
    python authkit.py token <kind> [email]  # print one token

Kinds:
    valid        a good token for <email> (default: Dr. Patel); the id is the mock sign-in's id
    staff        a good token for a McKesson staff member (group onboarding:admin)
    expired      signed correctly, but expired an hour ago
    tampered     a good signature, with the payload swapped for one claiming staff groups
    wrong_aud    signed correctly, issued for another API
    wrong_iss    signed correctly, issued by another issuer
    unknown_kid  signed with a key the key set does not publish
    none_alg     "alg":"none": no signature at all
    hs256        signed with a shared secret instead of the issuer's key

Run it with an environment that has PyJWT and cryptography, for example from apps/mckesson-onboard-bff-customer:
    poetry run python ../../docs/testing/tools/authkit.py init

Files go to AUTHKIT_DIR (default: <system temp>/authkit-demo), outside the repository.
"""

from __future__ import annotations

import base64
import functools
import json
import os
import sys
import tempfile
import time
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

ROOT = Path(os.environ.get("AUTHKIT_DIR") or Path(tempfile.gettempdir()) / "authkit-demo")
KEY = ROOT / "private.pem"
JWKS_DIR = ROOT / "jwks"
ISSUER = "https://issuer.demo.test/"
AUDIENCE = "api://demo"
KID = "demo-kid"
PORT = 9000


def init() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ROOT.mkdir(parents=True, exist_ok=True)
    KEY.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": KID, "alg": "RS256", "use": "sig"})
    JWKS_DIR.mkdir(exist_ok=True)
    (JWKS_DIR / "jwks.json").write_text(json.dumps({"keys": [jwk]}))
    print(f"keys written to {ROOT}")


def serve() -> None:
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(JWKS_DIR))
    print(f"serving the key set on http://127.0.0.1:{PORT}/jwks.json (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", PORT), handler).serve_forever()


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def claims(email: str, **over: object) -> dict:
    now = int(time.time())
    base = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        # the mock sign-in's id for this person: the customer link is bound to it
        "sub": "user-" + email.split("@")[0],
        "email": email,
        "groups": ["onboarding:user"],
        "org_id": "org-1",
        "iat": now,
        "exp": now + 3600,
    }
    base.update(over)
    return base


def token(kind: str, email: str) -> str:
    private = KEY.read_bytes()

    def signed(c: dict, kid: str = KID) -> str:
        return jwt.encode(c, private, algorithm="RS256", headers={"kid": kid})

    now = int(time.time())
    if kind == "valid":
        return signed(claims(email))
    if kind == "staff":
        return signed(claims("staff@mckesson.com", groups=["onboarding:admin"]))
    if kind == "expired":
        return signed(claims(email, iat=now - 7200, exp=now - 3600))
    if kind == "wrong_aud":
        return signed(claims(email, aud="api://somebody-else"))
    if kind == "wrong_iss":
        return signed(claims(email, iss="https://evil-issuer.test/"))
    if kind == "unknown_kid":
        return signed(claims(email), kid="a-key-nobody-published")
    if kind == "tampered":
        header, _payload, sig = signed(claims(email)).split(".")
        forged = b64(claims(email, groups=["onboarding:admin"]))
        return f"{header}.{forged}.{sig}"
    if kind == "none_alg":
        return f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims(email))}."
    if kind == "hs256":
        return jwt.encode(claims(email), "some-shared-secret-value-0123456789", algorithm="HS256")
    raise SystemExit(f"unknown kind {kind!r}; see the list at the top of this file")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("init", "serve", "token"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "init":
        init()
    elif sys.argv[1] == "serve":
        serve()
    else:
        email = sys.argv[3] if len(sys.argv) > 3 else "amit.patel@patelophthalmology.example"
        print(token(sys.argv[2], email))
