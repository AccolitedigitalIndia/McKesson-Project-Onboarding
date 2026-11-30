"""Helpers shared by the staff BFF tests: the login settings and in-memory (mock) sessions."""

from __future__ import annotations

import time
from typing import Any

from auth_core.session_login import InMemorySessionStore, Session, Settings

ISSUER = "https://workforce.okta.test/oauth2/default"
WEB_ORIGIN = "http://localhost:5174"
COOKIE = "bff_internal_session"
ORIGIN = {"origin": WEB_ORIGIN}


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": "0oa-internal",
        "client_secret": "s3cret-value",
        "redirect_uri": f"{WEB_ORIGIN}/auth/callback",
        "web_origin": WEB_ORIGIN,
        "authorize_url": f"{ISSUER}/v1/authorize",
        "token_url": f"{ISSUER}/v1/token",
        "revoke_url": f"{ISSUER}/v1/revoke",
        "jwks_url": f"{ISSUER}/v1/keys",
        "cookie_name": COOKIE,
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
    }
    values.update(overrides)
    return Settings(**values)


def memory_session(
    store: InMemorySessionStore,
    email: str,
    *,
    age_seconds: float = 0,
    name: str = "Staff Person",
    groups: list[str] | None = None,
) -> str:
    """An in-process (mock federation) session for `email`, created and last used `age_seconds`
    ago. `groups` are what the identity provider said: they decide nothing (what the person may do
    is read from the database)."""
    then = time.time() - age_seconds
    return store.create(
        Session(
            sub="staff-test",
            email=email,
            groups=list(groups or []),
            access_token="at",
            refresh_token=None,
            access_expires_at=time.time() + 3600,
            created_at=then,
            last_seen_at=then,
            name=name,
        )
    )
