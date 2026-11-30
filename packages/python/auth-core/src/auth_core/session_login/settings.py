"""Environment-driven settings for the server-side Okta login (shared by the BFFs)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlparse

import httpx

from auth_core.log import get_logger
from auth_core.oidc import is_development_env

logger = get_logger(__name__)

DEFAULT_SCOPES = "openid profile email offline_access"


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
    cookie_secure: bool
    session_idle_seconds: int
    session_absolute_seconds: int
    # Okta endpoints. Empty until filled from an env override or from Okta's
    # discovery document (see resolve_endpoints).
    authorize_url: str = ""
    token_url: str = ""
    revoke_url: str = ""
    jwks_url: str = ""
    scopes: str = DEFAULT_SCOPES
    cookie_name: str = "session"
    # Where the browser lands after a successful login, relative to web_origin.
    post_login_path: str = "/"
    # Refresh the access token this long before it expires.
    refresh_skew_seconds: int = 60
    # Sender-constrain tokens with DPoP (RFC 9449). The Okta app must allow it
    # ("Require DPoP header in token requests"); off keeps plain bearer tokens.
    dpop_enabled: bool = False
    # "okta": real Okta org. "mock": local-dev identity gateway with no Okta
    # calls at all (SIGNIN_GATEWAY=mock; refused outside local/development).
    gateway: str = "okta"
    # Where a failed login lands (the sign-in failure screen), absolute URL.
    # Empty means <web_origin>/login/error. A `ref` support reference is added.
    login_failure_url: str = ""
    # Where a sign-in the portal refuses for want of a role lands (the staff app's "your role is
    # being set up" page), absolute URL. Empty means <web_origin>/role-pending. Used by the staff
    # BFF only (build_auth_router(role_pending_redirect=True)).
    staff_pending_url: str = ""
    # How long before an idle timeout the web app warns the user (1.9a).
    session_warning_seconds: int = 300
    # True (default): the session cookie lives as long as the session. False: a browser-session
    # cookie with no lifetime, which the browser drops when it is closed (the server-side
    # session still ends on its own idle and maximum timeouts).
    session_cookie_persistent: bool = True

    @property
    def post_login_url(self) -> str:
        path = self.post_login_path if self.post_login_path.startswith("/") else "/"
        return f"{self.web_origin}{path}"

    @property
    def failure_url(self) -> str:
        return self.login_failure_url or f"{self.web_origin}/login/error"

    @property
    def pending_url(self) -> str:
        return self.staff_pending_url or f"{self.web_origin}/role-pending"

    @property
    def is_mock(self) -> bool:
        return self.gateway == GATEWAY_MOCK


_REQUIRED = ("OKTA_ISSUER", "OKTA_CLIENT_ID", "OKTA_CLIENT_SECRET", "OKTA_REDIRECT_URI")

GATEWAY_OKTA = "okta"
GATEWAY_MOCK = "mock"


def signin_gateway() -> str:
    """Which identity gateway this process uses (SIGNIN_GATEWAY, default okta)."""
    value = os.getenv("SIGNIN_GATEWAY", GATEWAY_OKTA).strip().lower()
    if value not in (GATEWAY_OKTA, GATEWAY_MOCK):
        raise ConfigError(f"SIGNIN_GATEWAY must be '{GATEWAY_OKTA}' or '{GATEWAY_MOCK}'")
    return value


def okta_env_present() -> bool:
    """True if any of the required Okta variables is set (even if others are missing)."""
    return any(os.getenv(name) for name in _REQUIRED)


def _persistent_cookie() -> bool:
    return os.getenv("SESSION_COOKIE_PERSISTENT", "true").strip().lower() != "false"


def _optional_url(name: str) -> str:
    value = os.getenv(name, "").strip()
    return absolute_url(name, value) if value else ""


def is_local_origin(origin: str) -> bool:
    """True for http(s)://localhost[:port] style origins (and *.localhost)."""
    parsed = urlparse(origin)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https"):
        return False
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def absolute_url(name: str, value: str) -> str:
    """Validate a redirect target from config: absolute http(s), no fragment.

    Outside local/development it must be https.
    """
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(f"{name} must be an absolute http(s) URL")
    if parsed.fragment:
        raise ConfigError(f"{name} must not contain a #fragment")
    if not is_development_env() and parsed.scheme != "https":
        raise ConfigError(f"{name} must use https outside local/development")
    return value


def load_mock_settings(default_cookie_name: str = "session") -> Settings:
    """Session settings for the mock gateway: cookies and timeouts, no Okta.

    Only allowed in local/development, like MOCK_AUTH. The Okta fields stay
    empty, so nothing can accidentally call a real tenant.
    """
    if not is_development_env():
        raise ConfigError(
            "SIGNIN_GATEWAY=mock is only allowed in ENVIRONMENT=local|development|dev"
        )
    web_origin = os.getenv("WEB_ORIGIN", "").rstrip("/")
    if not web_origin:
        raise ConfigError("WEB_ORIGIN is required when SIGNIN_GATEWAY=mock")
    # The mock signs people in with no real check, so it must only ever serve a
    # developer's own machine, even if a shared deploy sets ENVIRONMENT=dev.
    if not is_local_origin(web_origin):
        raise ConfigError("SIGNIN_GATEWAY=mock is only allowed with a localhost WEB_ORIGIN")
    return Settings(
        issuer="",
        client_id="",
        client_secret="",
        redirect_uri="",
        web_origin=web_origin,
        cookie_secure=os.getenv("COOKIE_SECURE", "false").lower() == "true",
        session_idle_seconds=int(os.getenv("SESSION_IDLE_SECONDS", "1800")),
        session_absolute_seconds=int(os.getenv("SESSION_ABSOLUTE_SECONDS", "28800")),
        cookie_name=os.getenv("SESSION_COOKIE_NAME") or default_cookie_name,
        post_login_path=os.getenv("POST_LOGIN_PATH") or "/",
        gateway=GATEWAY_MOCK,
        login_failure_url=_optional_url("LOGIN_FAILURE_URL"),
        staff_pending_url=_optional_url("STAFF_PENDING_URL"),
        session_warning_seconds=int(os.getenv("SESSION_WARNING_SECONDS", "300")),
        session_cookie_persistent=_persistent_cookie(),
    )


def load_settings(default_cookie_name: str = "session") -> Settings:
    if signin_gateway() == GATEWAY_MOCK:
        return load_mock_settings(default_cookie_name)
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
        cookie_secure=cookie_secure,
        session_idle_seconds=int(os.getenv("SESSION_IDLE_SECONDS", "1800")),
        session_absolute_seconds=int(os.getenv("SESSION_ABSOLUTE_SECONDS", "28800")),
        # Optional overrides; any left empty is read from Okta's discovery document.
        authorize_url=os.getenv("OKTA_AUTHORIZE_URL", ""),
        token_url=os.getenv("OKTA_TOKEN_URL", ""),
        revoke_url=os.getenv("OKTA_REVOKE_URL", ""),
        jwks_url=os.getenv("OKTA_JWKS_URL", ""),
        scopes=os.getenv("OKTA_SCOPES") or DEFAULT_SCOPES,
        cookie_name=os.getenv("SESSION_COOKIE_NAME") or default_cookie_name,
        post_login_path=os.getenv("POST_LOGIN_PATH") or "/",
        refresh_skew_seconds=int(os.getenv("SESSION_REFRESH_SKEW_SECONDS", "60")),
        dpop_enabled=os.getenv("OKTA_DPOP_ENABLED", "false").lower() == "true",
        login_failure_url=_optional_url("LOGIN_FAILURE_URL"),
        staff_pending_url=_optional_url("STAFF_PENDING_URL"),
        session_warning_seconds=int(os.getenv("SESSION_WARNING_SECONDS", "300")),
        session_cookie_persistent=_persistent_cookie(),
    )


# Okta discovery-document key -> Settings field.
_DISCOVERY_KEYS = {
    "authorization_endpoint": "authorize_url",
    "token_endpoint": "token_url",
    "revocation_endpoint": "revoke_url",
    "jwks_uri": "jwks_url",
}


def _legacy_endpoints(issuer: str) -> dict[str, Any]:
    """The custom-authorization-server layout (<issuer>/v1/...), used as a dev fallback."""
    return {
        "authorize_url": f"{issuer}/v1/authorize",
        "token_url": f"{issuer}/v1/token",
        "revoke_url": f"{issuer}/v1/revoke",
        "jwks_url": f"{issuer}/v1/keys",
    }


async def resolve_endpoints(client: httpx.AsyncClient, settings: Settings) -> Settings:
    """Fill any endpoint not set by env from Okta's discovery document.

    Env overrides always win. If discovery fails: in local/dev fall back to the
    <issuer>/v1/... layout with a warning; anywhere else refuse to start, since
    guessing endpoints in a real environment hides a misconfiguration.
    """
    if settings.is_mock:
        return settings  # no Okta to discover
    missing = [f for f in _DISCOVERY_KEYS.values() if not getattr(settings, f)]
    if not missing:
        return settings

    try:
        resp = await client.get(f"{settings.issuer}/.well-known/openid-configuration")
        resp.raise_for_status()
        doc = resp.json()
        if str(doc.get("issuer", "")).rstrip("/") != settings.issuer:
            raise ConfigError("discovery document issuer does not match OKTA_ISSUER")
        found: dict[str, Any] = {}
        for key, name in _DISCOVERY_KEYS.items():
            value = doc.get(key)
            if name in missing and isinstance(value, str) and value:
                found[name] = value
        unresolved = [name for name in missing if name not in found]
        if unresolved:
            raise ConfigError(f"discovery document has no value for: {', '.join(unresolved)}")
    except (httpx.HTTPError, ValueError, ConfigError) as e:
        if not is_development_env():
            raise ConfigError(
                f"Could not resolve Okta endpoints ({e}). Fix OKTA_ISSUER or set "
                "OKTA_AUTHORIZE_URL, OKTA_TOKEN_URL, OKTA_REVOKE_URL and OKTA_JWKS_URL."
            ) from e
        logger.warning("okta_discovery_failed_using_default_layout", error=str(e))
        legacy = _legacy_endpoints(settings.issuer)
        return replace(settings, **{name: legacy[name] for name in missing})

    logger.info("okta_endpoints_resolved", from_discovery=sorted(found))
    return replace(settings, **found)
