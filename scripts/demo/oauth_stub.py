"""A local OAuth 2.0 identity-provider stand-in for the Step 1 demo (development only).

It serves, over https with a self-signed certificate it makes itself:

    POST /token   the client-credentials grant: checks the client id and secret (HTTP Basic or form),
                  answers an RS256 access token (cid = the client id)
    GET  /keys    the JWKS the runner checks the token against

Usage (from the runner's virtualenv):

    python oauth_stub.py <port> <cert_dir>

The certificate is written to <cert_dir>/localhost.pem: point SSL_CERT_FILE at it for the ingest and
the runner, so they trust it. Nothing here is for a shared environment.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import ssl
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8443
CERTS = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
CLIENT_ID, CLIENT_SECRET = "ingest-demo", "ingest-demo-secret-0123456789"
ISSUER, AUDIENCE = f"https://localhost:{PORT}", "api://workflow-runner"
KID = "demo-key-1"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "use": "sig",
            "alg": "RS256",
            "kid": KID,
            "n": _b64(KEY.public_key().public_numbers().n),
            "e": _b64(KEY.public_key().public_numbers().e),
        }
    ]
}


def make_certificate() -> tuple[Path, Path]:
    CERTS.mkdir(parents=True, exist_ok=True)
    tls_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(tls_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(tls_key, hashes.SHA256())
    )
    pem = CERTS / "localhost.pem"
    key = CERTS / "localhost.key"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(
        tls_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return pem, key


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/keys":
            self._send(200, JWKS)
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/token":
            return self._send(404, {"error": "not_found"})
        form = parse_qs(self.rfile.read(int(self.headers.get("content-length", 0))).decode())
        client_id = (form.get("client_id") or [""])[0]
        secret = (form.get("client_secret") or [""])[0]
        basic = self.headers.get("authorization", "")
        if basic.lower().startswith("basic "):
            client_id, _, secret = base64.b64decode(basic[6:]).decode().partition(":")
        if (form.get("grant_type") or [""])[0] != "client_credentials":
            return self._send(400, {"error": "unsupported_grant_type"})
        if (client_id, secret) != (CLIENT_ID, CLIENT_SECRET):
            return self._send(401, {"error": "invalid_client"})
        now = int(time.time())
        token = jwt.encode(
            {"iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + 3600, "cid": client_id},
            KEY,
            algorithm="RS256",
            headers={"kid": KID},
        )
        print(f"token issued to {client_id}", flush=True)
        self._send(200, {"access_token": token, "token_type": "Bearer", "expires_in": 3600})

    def log_message(self, fmt: str, *args: object) -> None:
        print(fmt % args, flush=True)


if __name__ == "__main__":
    pem, key = make_certificate()
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(pem), str(key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f"oauth stub on https://localhost:{PORT} (cert {pem})", flush=True)
    server.serve_forever()
