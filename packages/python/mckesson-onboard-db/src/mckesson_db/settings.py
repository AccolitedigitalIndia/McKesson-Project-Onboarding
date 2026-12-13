"""Database connection settings, read from environment variables.

Every service builds its engine from the same variables, so an operator tunes the pool and the
timeouts per environment (a ConfigMap, a pipeline variable, a ``.env`` file) without a code change
or a new image. The connection itself (host, port, user, password, database, SSL) is still the one
``DATABASE_URL`` variable.

Variable                              Meaning (default)
``DB_POOL_SIZE``                      connections kept open per process (5)
``DB_MAX_OVERFLOW``                   extra connections allowed under load (5)
``DB_POOL_TIMEOUT_SECONDS``           how long to wait for a free connection (10)
``DB_POOL_RECYCLE_SECONDS``           replace a connection older than this (1800)
``DB_CONNECT_TIMEOUT_SECONDS``        give up opening a connection after this (10)
``DB_STATEMENT_TIMEOUT_MS``           the server aborts a statement running longer (30000)
``DB_IDLE_IN_TRANSACTION_TIMEOUT_MS`` the server ends a transaction left idle (60000)
``DB_APPLICATION_NAME``               shown in ``pg_stat_activity`` (the service's name)

Rules, the same for every variable:

* unset or blank: the default above;
* a malformed or out-of-range value: ``DbSettingsError`` naming the variable (a service should
  call ``DbSettings.from_env()`` at startup so a typo stops the deploy instead of the first
  request);
* the two timeouts also accept ``0`` (disabled) and ``none`` (do not send the setting at all, so
  the server's or the role's own value applies: needed behind a pooler in transaction mode such
  as PgBouncer, which rejects unknown startup parameters).
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 5
DEFAULT_POOL_TIMEOUT_SECONDS = 10.0
DEFAULT_POOL_RECYCLE_SECONDS = 1800
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0
DEFAULT_STATEMENT_TIMEOUT_MS = 30_000
DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS = 60_000

# PostgreSQL's timeout settings are 32-bit integers of milliseconds; a larger value is rejected
# by the server on the first connection.
MAX_TIMEOUT_MS = 2_147_483_647

# PostgreSQL keeps at most 63 bytes of application_name and silently cuts the rest.
_MAX_APPLICATION_NAME = 63


class DbSettingsError(ValueError):
    """A DB_* environment variable has a value that cannot be used."""


def _read(environ: Mapping[str, str], name: str) -> str | None:
    raw = environ.get(name)
    if raw is None:
        return None
    return raw.strip() or None  # blank counts as unset, so an empty line in a .env file is safe


def _is_plain_integer(raw: str) -> bool:
    """ASCII digits with an optional sign: what a shell script or Helm would also call a number.

    ``int()`` alone also accepts ``1_000`` and non-ASCII digits.
    """
    digits = raw[1:] if raw[:1] in ("-", "+") else raw
    return digits.isascii() and digits.isdigit()


def _whole_number(environ: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    raw = _read(environ, name)
    if raw is None:
        return default
    if not _is_plain_integer(raw):
        raise DbSettingsError(f"{name} must be a whole number, got {raw!r}")
    value = int(raw)
    if value < minimum:
        raise DbSettingsError(f"{name} must be at least {minimum}, got {value}")
    return value


def _seconds(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = _read(environ, name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise DbSettingsError(f"{name} must be a number of seconds, got {raw!r}") from None
    if not (math.isfinite(value) and value > 0):  # rejects nan and infinity
        raise DbSettingsError(f"{name} must be greater than 0, got {raw!r}")
    return value


def _timeout_ms(environ: Mapping[str, str], name: str, default: int | None) -> int | None:
    raw = _read(environ, name)
    if raw is None:
        return default
    if raw.lower() == "none":
        return None
    if not _is_plain_integer(raw):
        raise DbSettingsError(
            f"{name} must be a whole number of milliseconds, 0 or 'none', got {raw!r}"
        )
    value = int(raw)
    if value < 0:
        raise DbSettingsError(f"{name} must be 0 or more, got {value}")
    if value > MAX_TIMEOUT_MS:
        raise DbSettingsError(f"{name} must be at most {MAX_TIMEOUT_MS}, got {value}")
    return value


@dataclass(frozen=True)
class DbSettings:
    """The engine's pool and timeout settings. Defaults match ``create_db_engine``."""

    application_name: str
    pool_size: int = DEFAULT_POOL_SIZE
    max_overflow: int = DEFAULT_MAX_OVERFLOW
    pool_timeout_seconds: float = DEFAULT_POOL_TIMEOUT_SECONDS
    pool_recycle_seconds: int = DEFAULT_POOL_RECYCLE_SECONDS
    connect_timeout_seconds: float = DEFAULT_CONNECT_TIMEOUT_SECONDS
    statement_timeout_ms: int | None = DEFAULT_STATEMENT_TIMEOUT_MS
    idle_in_transaction_timeout_ms: int | None = DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS

    @classmethod
    def from_env(
        cls, *, application_name: str, environ: Mapping[str, str] | None = None
    ) -> DbSettings:
        """Read the ``DB_*`` variables (``os.environ`` unless ``environ`` is given).

        ``application_name`` is the service's own name; ``DB_APPLICATION_NAME`` overrides it.
        """
        env = os.environ if environ is None else environ
        name = _read(env, "DB_APPLICATION_NAME") or application_name
        if len(name.encode()) > _MAX_APPLICATION_NAME:
            raise DbSettingsError(
                f"DB_APPLICATION_NAME must be at most {_MAX_APPLICATION_NAME} bytes, "
                f"got {len(name.encode())}"
            )
        return cls(
            application_name=name,
            pool_size=_whole_number(env, "DB_POOL_SIZE", DEFAULT_POOL_SIZE, minimum=1),
            max_overflow=_whole_number(env, "DB_MAX_OVERFLOW", DEFAULT_MAX_OVERFLOW, minimum=0),
            pool_timeout_seconds=_seconds(
                env, "DB_POOL_TIMEOUT_SECONDS", DEFAULT_POOL_TIMEOUT_SECONDS
            ),
            pool_recycle_seconds=_whole_number(
                env, "DB_POOL_RECYCLE_SECONDS", DEFAULT_POOL_RECYCLE_SECONDS, minimum=1
            ),
            connect_timeout_seconds=_seconds(
                env, "DB_CONNECT_TIMEOUT_SECONDS", DEFAULT_CONNECT_TIMEOUT_SECONDS
            ),
            statement_timeout_ms=_timeout_ms(
                env, "DB_STATEMENT_TIMEOUT_MS", DEFAULT_STATEMENT_TIMEOUT_MS
            ),
            idle_in_transaction_timeout_ms=_timeout_ms(
                env, "DB_IDLE_IN_TRANSACTION_TIMEOUT_MS", DEFAULT_IDLE_IN_TRANSACTION_TIMEOUT_MS
            ),
        )

    def engine_kwargs(self) -> dict[str, Any]:
        """Keyword arguments for ``create_db_engine`` (everything except the URL)."""
        return {
            "application_name": self.application_name,
            "pool_size": self.pool_size,
            "max_overflow": self.max_overflow,
            "pool_timeout_seconds": self.pool_timeout_seconds,
            "pool_recycle_seconds": self.pool_recycle_seconds,
            "connect_timeout_seconds": self.connect_timeout_seconds,
            "statement_timeout_ms": self.statement_timeout_ms,
            "idle_in_transaction_timeout_ms": self.idle_in_transaction_timeout_ms,
        }
