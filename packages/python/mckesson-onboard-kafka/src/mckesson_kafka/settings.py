"""The Kafka connection, from the environment, checked before anything connects.

Production rules, enforced here so no service has to remember them:

- ``PLAINTEXT`` and ``SASL_PLAINTEXT`` send data (and a SASL password) in the clear: allowed only
  with ``ENVIRONMENT=local``. An unset ``ENVIRONMENT`` counts as production (ADR-0007).
- SASL mechanisms are the ones that need no extra client code: ``PLAIN``, ``SCRAM-SHA-256``,
  ``SCRAM-SHA-512``. ``OAUTHBEARER`` and ``GSSAPI`` are refused with a message, not half-supported.
- TLS takes a private CA and, for mutual TLS, a client certificate and key (``*_SSL_CAFILE`` and the
  others); the files must exist.

The prefix is ``KAFKA_`` by default, so a service that talks to two clusters can read the second
with another prefix (``KAFKA_EVENTS_``).
"""

from __future__ import annotations

import os
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROTOCOLS = ("PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL")
CLEAR_TEXT = ("PLAINTEXT", "SASL_PLAINTEXT")
SASL_MECHANISMS = ("PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512")


@dataclass(frozen=True)
class KafkaSettings:
    bootstrap_servers: str
    security_protocol: str = "PLAINTEXT"
    sasl_mechanism: str | None = None
    sasl_username: str | None = None
    sasl_password: str | None = field(default=None, repr=False)
    ssl_cafile: str | None = None
    ssl_certfile: str | None = None
    ssl_keyfile: str | None = field(default=None, repr=False)

    def client_options(self) -> dict[str, Any]:
        """The connection keyword arguments for an aiokafka consumer, producer or admin client."""
        options: dict[str, Any] = {
            "bootstrap_servers": self.bootstrap_servers,
            "security_protocol": self.security_protocol,
        }
        if self.security_protocol.startswith("SASL"):
            options.update(
                sasl_mechanism=self.sasl_mechanism,
                sasl_plain_username=self.sasl_username,
                sasl_plain_password=self.sasl_password,
            )
        if "SSL" in self.security_protocol:
            context = ssl.create_default_context(cafile=self.ssl_cafile)
            if self.ssl_certfile:
                context.load_cert_chain(self.ssl_certfile, self.ssl_keyfile)
            options["ssl_context"] = context
        return options

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None, prefix: str = "KAFKA_"
    ) -> KafkaSettings:
        env = os.environ if environ is None else environ

        def get(name: str) -> str | None:
            return env.get(f"{prefix}{name}", "").strip() or None

        servers = get("BOOTSTRAP_SERVERS")
        if not servers:
            raise RuntimeError(f"{prefix}BOOTSTRAP_SERVERS is required")
        protocol = (get("SECURITY_PROTOCOL") or "PLAINTEXT").upper()
        if protocol not in PROTOCOLS:
            raise RuntimeError(f"{prefix}SECURITY_PROTOCOL must be one of: {', '.join(PROTOCOLS)}")
        if protocol in CLEAR_TEXT and env.get("ENVIRONMENT", "").strip().lower() != "local":
            raise RuntimeError(
                f"{prefix}SECURITY_PROTOCOL={protocol} sends data in clear text: it is allowed "
                "only with ENVIRONMENT=local. Use SSL or SASL_SSL"
            )
        mechanism = (get("SASL_MECHANISM") or "").upper() or None
        username, password = get("SASL_USERNAME"), get("SASL_PASSWORD")
        if protocol.startswith("SASL"):
            if mechanism not in SASL_MECHANISMS:
                raise RuntimeError(
                    f"{prefix}SASL_MECHANISM must be one of: {', '.join(SASL_MECHANISMS)} "
                    "(OAUTHBEARER and GSSAPI are not supported)"
                )
            if not (username and password):
                raise RuntimeError(
                    f"{prefix}SASL_USERNAME and {prefix}SASL_PASSWORD are required "
                    f"with {prefix}SECURITY_PROTOCOL={protocol}"
                )
        cafile, certfile, keyfile = get("SSL_CAFILE"), get("SSL_CERTFILE"), get("SSL_KEYFILE")
        if bool(certfile) != bool(keyfile):
            raise RuntimeError(f"{prefix}SSL_CERTFILE and {prefix}SSL_KEYFILE go together")
        if (cafile or certfile) and "SSL" not in protocol:
            raise RuntimeError(
                f"{prefix}SSL_* files need {prefix}SECURITY_PROTOCOL SSL or SASL_SSL"
            )
        for name, path in (
            ("SSL_CAFILE", cafile),
            ("SSL_CERTFILE", certfile),
            ("SSL_KEYFILE", keyfile),
        ):
            if path and not Path(path).is_file():
                raise RuntimeError(f"{prefix}{name} is not a file that exists")
        return cls(servers, protocol, mechanism, username, password, cafile, certfile, keyfile)
