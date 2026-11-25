"""Generate a development ES256 key pair for the BFF -> service tokens (ADR-0006).

    python scripts/gen_service_keys.py [--kid k1]

Prints the environment lines to paste (not commit) into the BFF's and the service's `.env`:
the BFF signs with SERVICE_TOKEN_PRIVATE_KEY_PEM, each service verifies with the public key it
finds under the token's key id in SERVICE_TOKEN_PUBLIC_KEYS. PEMs are written on one line with
`\\n` escapes. Needs the `cryptography` package.
"""

from __future__ import annotations

import argparse
import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def generate(kid: str) -> dict[str, str]:
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return {
        "SERVICE_TOKEN_KID": kid,
        "SERVICE_TOKEN_PRIVATE_KEY_PEM": private_pem.strip().replace("\n", "\\n"),
        "SERVICE_TOKEN_PUBLIC_KEYS": json.dumps({kid: public_pem.strip().replace("\n", "\\n")}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--kid", default="k1", help="key id (default k1)")
    args = parser.parse_args()
    for name, value in generate(args.kid).items():
        print(f"{name}='{value}'")


if __name__ == "__main__":
    main()
