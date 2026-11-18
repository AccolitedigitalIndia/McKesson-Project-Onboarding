"""Environment-driven settings for the Okta (workforce) login."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from auth_core.oidc import is_development_env


class ConfigError(RuntimeError):
    """Required auth configuration is missing or unsafe."""


@dataclass(frozen=True)
class Settings:
    issuer: str  # e.g. https://<org>.okta.com/oauth2/default (no trailing slash)
    client_id: str
    # repr=False: must never reach logs.
    client_secret: str = field(repr=False)
    redirect_uri: str  # where Okta sends the browser back: <web origin>/auth/callback
    web_origin: str  # browser origin (post-login redirect target and CSRF origin check)
    jwks_url: str
    cookie_secure: bool
    session_idle_seconds: int
    session_absolute_seconds: int

    @property
    def authorize_url(self) -> str:
        return f"{self.issuer}/v1/authorize"

    @property
    def token_url(self) -> str:
        return f"{self.issuer}/v1/token"

    @property
    def revoke_url(self) -> str:
        return f"{self.issuer}/v1/revoke"


_REQUIRED = ("OKTA_ISSUER", "OKTA_CLIENT_ID", "OKTA_CLIENT_SECRET", "OKTA_REDIRECT_URI")


def load_settings() -> Settings:
    missing = [name for name in _REQUIRED if not os.getenv(name)]
    if missing:
        raise ConfigError(f"Missing required environment variables: {', '.join(missing)}")

    issuer = os.environ["OKTA_ISSUER"].rstrip("/")
    redirect_uri = os.environ["OKTA_REDIRECT_URI"]
    web_origin = os.getenv("WEB_ORIGIN", "").rstrip("/")
    if not web_origin:
        # Default: the origin of the redirect URI (same-origin via the Vite proxy).
        scheme, _, rest = redirect_uri.partition("://")
        web_origin = f"{scheme}://{rest.split('/', 1)[0]}"

    dev = is_development_env()
    cookie_secure = os.getenv("COOKIE_SECURE", "false" if dev else "true").lower() == "true"
    if not dev and not cookie_secure:
        raise ConfigError("COOKIE_SECURE must be true outside local/development")

    return Settings(
        issuer=issuer,
        client_id=os.environ["OKTA_CLIENT_ID"],
        client_secret=os.environ["OKTA_CLIENT_SECRET"],
        redirect_uri=redirect_uri,
        web_origin=web_origin,
        jwks_url=os.getenv("OKTA_JWKS_URL") or f"{issuer}/v1/keys",
        cookie_secure=cookie_secure,
        session_idle_seconds=int(os.getenv("SESSION_IDLE_SECONDS", "1800")),
        session_absolute_seconds=int(os.getenv("SESSION_ABSOLUTE_SECONDS", "28800")),
    )
