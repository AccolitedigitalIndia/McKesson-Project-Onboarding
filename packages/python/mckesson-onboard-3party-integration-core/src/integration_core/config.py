"""Framework-level configuration: request/response timeouts and the exchange audit (ADR-0011).

Both are read from the environment and validated when the host starts, so a bad value stops the
start instead of surfacing on the first vendor call. Nothing here is vendor-specific.

Timeouts, most specific first: ``<VENDOR>_TIMEOUT_<PART>_SECONDS``, then the framework-wide
``INTEGRATION_TIMEOUT_<PART>_SECONDS``, then the built-in default. ``PART`` is ``CONNECT``,
``REQUEST`` (sending the request), ``RESPONSE`` (waiting for each chunk of the answer) or ``TOTAL``
(one whole attempt).

Audit (``INTEGRATION_AUDIT_*``): whether every attempt is archived, whether bodies are kept, the
size cap, and where the Blob sink writes. How long a record stays hot, when it moves to the cold
tier and when it is deleted is not set here: the storage lifecycle rule in Terraform
(``lifecycle_rules`` in ``infra/terraform/envs/*/data.tfvars``) is the one source of those numbers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from integration_core.exchange import MAX_BODY_BYTES

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def _text(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, default).strip()


def _number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {raw!r}")
    return value


def _integer(env: Mapping[str, str], name: str, default: int) -> int:
    value = _number(env, name, default)
    if value != int(value):
        raise ValueError(f"{name} must be a whole number")
    return int(value)


def _flag(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")


@dataclass(frozen=True)
class Timeouts:
    """Seconds. ``request`` is the time allowed to send the request, ``response`` the time allowed
    for the vendor to answer (per read: each chunk). ``total`` is the ceiling of one attempt,
    including a slow trickle of bytes that the per-read timeout would never catch."""

    connect: float = 3.0
    request: float = 10.0
    response: float = 10.0
    total: float = 30.0

    def __post_init__(self) -> None:
        parts = (self.connect, self.request, self.response, self.total)
        if not all(math.isfinite(p) for p in parts):
            raise ValueError("timeouts must be finite numbers")
        if min(parts) <= 0:
            raise ValueError("timeouts must be positive")

    @classmethod
    def from_env(
        cls,
        vendor: str | None = None,
        env: Mapping[str, str] | None = None,
        defaults: Timeouts | None = None,
    ) -> Timeouts:
        """The timeouts for ``vendor`` (e.g. ``"NPI"``), falling back to the framework-wide
        ``INTEGRATION_TIMEOUT_*`` values and then to ``defaults`` (the vendor's own, else the
        framework's). Raises ``ValueError``."""
        if env is None:
            import os

            env = os.environ
        defaults = defaults or cls()

        def pick(part: str, default: float) -> float:
            value = _number(env, f"INTEGRATION_TIMEOUT_{part}_SECONDS", default)
            if vendor:
                value = _number(env, f"{vendor.upper()}_TIMEOUT_{part}_SECONDS", value)
            return value

        return cls(
            connect=pick("CONNECT", defaults.connect),
            request=pick("REQUEST", defaults.request),
            response=pick("RESPONSE", defaults.response),
            total=pick("TOTAL", defaults.total),
        )


@dataclass(frozen=True)
class AuditConfig:
    """What is archived of each vendor exchange, and where (ADR-0011 D8).

    Off by default. ``store_bodies`` false keeps only the metadata (url without secrets, status,
    timing, attempt). Bodies are always redacted (``redact_body``) before they are kept.
    Retention is not set here: the storage lifecycle rule in Terraform is the one source of how long
    a record stays hot, when it goes cold and when it is deleted.
    """

    enabled: bool = False
    store_bodies: bool = True
    max_body_bytes: int = MAX_BODY_BYTES
    account_url: str = ""  # https://<account>.blob.core.windows.net; required when enabled
    container: str = "3-party-api-logs"
    path_prefix: str = "exchanges"

    def __post_init__(self) -> None:
        if self.max_body_bytes <= 0:
            raise ValueError("INTEGRATION_AUDIT_MAX_BODY_BYTES must be positive")
        if self.enabled and not (self.container and self.path_prefix):
            raise ValueError("an enabled audit needs a container and a path prefix")
        if self.enabled and not self.account_url.startswith("https://"):
            raise ValueError("an enabled audit needs INTEGRATION_AUDIT_ACCOUNT_URL (https://...)")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AuditConfig:
        if env is None:
            import os

            env = os.environ
        d = cls()
        return cls(
            enabled=_flag(env, "INTEGRATION_AUDIT_ENABLED", d.enabled),
            store_bodies=_flag(env, "INTEGRATION_AUDIT_STORE_BODIES", d.store_bodies),
            max_body_bytes=_integer(env, "INTEGRATION_AUDIT_MAX_BODY_BYTES", d.max_body_bytes),
            account_url=_text(env, "INTEGRATION_AUDIT_ACCOUNT_URL", d.account_url).rstrip("/"),
            container=_text(env, "INTEGRATION_AUDIT_CONTAINER", d.container),
            path_prefix=_text(env, "INTEGRATION_AUDIT_PATH_PREFIX", d.path_prefix).strip("/"),
        )

    def blob_path(
        self, adapter: str, operation: str, request_id: str | None, attempt: int, at: datetime
    ) -> str:
        """Where one record goes: by day first, so the lifecycle rule and a search by date are
        cheap. ``request_id`` ties it to the logs; with none, the time keeps the name unique."""
        ident = request_id or at.strftime("%H%M%S%f")
        return f"{self.path_prefix}/{at:%Y/%m/%d}/{adapter}/{operation}/{ident}-{attempt}.json"
