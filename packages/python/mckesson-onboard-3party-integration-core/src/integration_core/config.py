"""Framework-level configuration: request/response timeouts and the exchange audit (ADR-0010).

Both are read from the environment and validated when the host starts, so a bad value stops the
start instead of surfacing on the first vendor call. Nothing here is vendor-specific.

Timeouts, most specific first: ``<VENDOR>_TIMEOUT_<PART>_SECONDS``, then the framework-wide
``INTEGRATION_TIMEOUT_<PART>_SECONDS``, then the built-in default. ``PART`` is ``CONNECT``,
``REQUEST`` (sending the request), ``RESPONSE`` (waiting for each chunk of the answer) or ``TOTAL``
(one whole attempt).

Audit (``INTEGRATION_AUDIT_*``): whether every attempt is archived, whether bodies are kept, the
size cap, and how long a record stays in hot storage before it moves to the cold tier and before it
is deleted. The Blob sink writes each record to the account's default (hot) tier; the storage
account's lifecycle rule (``AuditConfig.lifecycle_rule``, applied by Terraform) moves it to the cold
tier after ``hot_days`` and deletes it after ``delete_after_days``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from integration_core.exchange import MAX_BODY_BYTES

COLD_TIERS = ("cool", "cold", "archive")
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def _text(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, default).strip()


def _number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None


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
        if min(self.connect, self.request, self.response, self.total) <= 0:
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
    """What is archived of each vendor exchange, and for how long (ADR-0010 D8).

    Off by default. ``store_bodies`` false keeps only the metadata (url without secrets, status,
    timing, attempt). Bodies are always redacted (``redact_body``) before they are kept.
    ``hot_days`` is how long a record stays in the hot tier; then it moves to ``cold_tier``;
    ``delete_after_days`` (0: never) is when it is removed.
    """

    enabled: bool = False
    store_bodies: bool = True
    max_body_bytes: int = MAX_BODY_BYTES
    account_url: str = ""  # https://<account>.blob.core.windows.net; required when enabled
    container: str = "3-party-api-logs"
    path_prefix: str = "exchanges"
    hot_days: int = 30
    cold_tier: str = "cold"
    delete_after_days: int = 2555  # about 7 years

    def __post_init__(self) -> None:
        if self.max_body_bytes <= 0:
            raise ValueError("INTEGRATION_AUDIT_MAX_BODY_BYTES must be positive")
        if self.cold_tier not in COLD_TIERS:
            raise ValueError(f"INTEGRATION_AUDIT_COLD_TIER must be one of {', '.join(COLD_TIERS)}")
        if self.hot_days < 0 or self.delete_after_days < 0:
            raise ValueError("audit retention days cannot be negative")
        if self.delete_after_days and self.delete_after_days <= self.hot_days:
            raise ValueError(
                "INTEGRATION_AUDIT_DELETE_AFTER_DAYS must be later than the hot period"
            )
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
            hot_days=_integer(env, "INTEGRATION_AUDIT_HOT_DAYS", d.hot_days),
            cold_tier=_text(env, "INTEGRATION_AUDIT_COLD_TIER", d.cold_tier).lower(),
            delete_after_days=_integer(
                env, "INTEGRATION_AUDIT_DELETE_AFTER_DAYS", d.delete_after_days
            ),
        )

    @property
    def blob_tier(self) -> str:
        """The Azure access tier name for ``cold_tier``."""
        return self.cold_tier.capitalize()

    def blob_path(
        self, adapter: str, operation: str, request_id: str | None, attempt: int, at: datetime
    ) -> str:
        """Where one record goes: by day first, so the lifecycle rule and a search by date are
        cheap. ``request_id`` ties it to the logs; with none, the time keeps the name unique."""
        ident = request_id or at.strftime("%H%M%S%f")
        return f"{self.path_prefix}/{at:%Y/%m/%d}/{adapter}/{operation}/{ident}-{attempt}.json"

    def lifecycle_rule(self) -> dict[str, Any]:
        """The Azure Storage management-policy rule that carries this policy out: move to the cold
        tier after ``hot_days``, delete after ``delete_after_days``. For infrastructure to apply
        (Terraform/Bicep/``az storage account management-policy``); the app never calls it."""
        actions: dict[str, Any] = {}
        tier_action = {"cool": "tierToCool", "cold": "tierToCold", "archive": "tierToArchive"}[
            self.cold_tier
        ]
        actions[tier_action] = {"daysAfterModificationGreaterThan": self.hot_days}
        if self.delete_after_days:
            actions["delete"] = {"daysAfterModificationGreaterThan": self.delete_after_days}
        return {
            "name": "integration-audit-retention",
            "enabled": self.enabled,
            "type": "Lifecycle",
            "definition": {
                "filters": {
                    "blobTypes": ["blockBlob"],
                    "prefixMatch": [f"{self.container}/{self.path_prefix}/"],
                },
                "actions": {"baseBlob": actions},
            },
        }
