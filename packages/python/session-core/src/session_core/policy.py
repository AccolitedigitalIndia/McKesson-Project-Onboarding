"""Every lifetime and limit of the session design, read from the environment.

======================================  =======  =========================================
Variable                                Default  Meaning
======================================  =======  =========================================
``SESSION_IDLE_TIMEOUT_SECONDS``        300      a session with no activity for this long ends
``SESSION_MAX_LIFETIME_SECONDS``        28800    a session ends this long after sign-in, whatever
``SESSION_ROLE_REFRESH_SECONDS``        900      no effect now (permissions are read on every call)
``SERVICE_TOKEN_TTL_SECONDS``           60       life of a service token (at most 300)
``SESSION_TOUCH_INTERVAL_SECONDS``      30       how often "last seen" is written
``SERVICE_TOKEN_MAX_TENANTS``           50       most tenants one service token may list
======================================  =======  =========================================

A blank variable means the default. A value that is not a whole number above zero stops the
start-up with an error that names the variable.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta

from session_core.errors import AuthConfigError

MAX_SERVICE_TOKEN_TTL_SECONDS = 300


def _seconds(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise AuthConfigError(f"{name} must be a whole number of seconds above zero") from None
    if value <= 0:
        raise AuthConfigError(f"{name} must be a whole number of seconds above zero")
    return value


@dataclass(frozen=True)
class SessionPolicy:
    idle_timeout: timedelta
    max_lifetime: timedelta
    role_refresh_interval: timedelta
    service_token_ttl: timedelta
    touch_interval: timedelta
    max_tenants: int

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> SessionPolicy:
        env = os.environ if environ is None else environ
        idle = _seconds(env, "SESSION_IDLE_TIMEOUT_SECONDS", 300)
        maximum = _seconds(env, "SESSION_MAX_LIFETIME_SECONDS", 28800)
        ttl = _seconds(env, "SERVICE_TOKEN_TTL_SECONDS", 60)
        if ttl > MAX_SERVICE_TOKEN_TTL_SECONDS:
            raise AuthConfigError(
                f"SERVICE_TOKEN_TTL_SECONDS must be at most {MAX_SERVICE_TOKEN_TTL_SECONDS}"
            )
        if idle > maximum:
            raise AuthConfigError(
                "SESSION_IDLE_TIMEOUT_SECONDS must not exceed SESSION_MAX_LIFETIME_SECONDS"
            )
        touch = _seconds(env, "SESSION_TOUCH_INTERVAL_SECONDS", 30)
        if touch >= idle:
            raise AuthConfigError(
                "SESSION_TOUCH_INTERVAL_SECONDS must be shorter than SESSION_IDLE_TIMEOUT_SECONDS"
            )
        return cls(
            idle_timeout=timedelta(seconds=idle),
            max_lifetime=timedelta(seconds=maximum),
            role_refresh_interval=timedelta(
                seconds=_seconds(env, "SESSION_ROLE_REFRESH_SECONDS", 900)
            ),
            service_token_ttl=timedelta(seconds=ttl),
            touch_interval=timedelta(seconds=touch),
            max_tenants=_seconds(env, "SERVICE_TOKEN_MAX_TENANTS", 50),
        )
