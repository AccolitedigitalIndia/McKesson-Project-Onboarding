"""Sign-in flow settings. Every TBC value is read from the environment.

See apps/bff-customer/.env.local for the variables and their defaults.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlparse

from auth_core.session_login import ConfigError
from auth_core.session_login.settings import absolute_url


class EnumerationMode(StrEnum):
    # Unknown email -> the 0.2 "We couldn't find your account" screen.
    EXPLICIT = "explicit"
    # Unknown email -> the password screen anyway; the attempt then fails
    # with the same "That password isn't right" message as a wrong password,
    # so the screens never reveal whether an account exists.
    GENERIC = "generic"


@dataclass(frozen=True)
class SigninConfig:
    # Owned by McKesson Identity & Security (TBC). Default per the designs.
    enumeration_mode: EnumerationMode = EnumerationMode.EXPLICIT
    # How long one sign-in attempt (email -> code) may take.
    transaction_ttl_seconds: int = 600
    # How long an okta_js activation attempt (link opened -> account set up) may take:
    # choosing a method, a compliant password and the emailed code can exceed 10 minutes.
    activation_ttl_seconds: int = 1800
    # How long the held last step (3.12, a new passkey or "Not now") may stay open after both
    # factors passed. Shorter than a whole attempt: a signed-in identity with Okta tokens is
    # held in this process's memory meanwhile, so it should not wait long.
    replace_passkey_ttl_seconds: int = 300
    # Wrong codes allowed before the attempt is ended (designs: "Attempt 2 of 3").
    max_code_attempts: int = 3
    # Minimum gap between "Resend" requests.
    resend_cooldown_seconds: int = 30
    # Prefix of the support reference shown on the failure screen.
    reference_prefix: str = "MCK-AUTH"
    # Domain discovery (TBC): emails on these domains are McKesson staff, who
    # sign in through the staff app and McKesson's identity provider instead.
    staff_email_domains: frozenset[str] = frozenset()
    # Staff app sign-in entry (bff-internal /auth/login); login_hint is added.
    staff_signin_url: str = ""
    # "gateway": the BFF drives sign-in through an IdentityGateway (/auth/signin/identify...).
    # "okta_js": the browser drives Okta (okta-auth-js); the BFF only starts and completes it.
    transport: str = "gateway"
    # Invitation service (services/invitation-service): "Request a new invitation" under okta_js.
    # Server to server with a shared key; unset means the resend answers the failed screen.
    invitation_service_url: str = ""
    invitation_service_api_key: str = field(default="", repr=False)

    def is_staff_email(self, email: str) -> bool:
        domain = email.rpartition("@")[2].lower()
        return bool(self.staff_signin_url) and domain in self.staff_email_domains


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be an integer") from e
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    return value


def _staff_signin_url() -> str:
    value = os.getenv("STAFF_SIGNIN_URL", "").strip()
    return absolute_url("STAFF_SIGNIN_URL", value) if value else ""


def _is_in_cluster_http(value: str) -> bool:
    # A Kubernetes Service name (no dots, or *.svc[.cluster.local]) never leaves the cluster,
    # so plain http is accepted for it; any other host still has to be https.
    parsed = urlparse(value)
    host = parsed.hostname or ""
    in_cluster = "." not in host or host.endswith((".svc", ".svc.cluster.local"))
    return parsed.scheme == "http" and bool(host) and in_cluster and not parsed.fragment


def _invitation_service_url() -> str:
    value = os.getenv("INVITATION_SERVICE_URL", "").strip().rstrip("/")
    if not value or _is_in_cluster_http(value):
        return value
    return absolute_url("INVITATION_SERVICE_URL", value)


def load_signin_config() -> SigninConfig:
    raw_mode = os.getenv("SIGNIN_ENUMERATION_MODE", EnumerationMode.EXPLICIT.value).lower()
    try:
        mode = EnumerationMode(raw_mode)
    except ValueError as e:
        raise ConfigError("SIGNIN_ENUMERATION_MODE must be 'explicit' or 'generic'") from e
    transport = os.getenv("SIGNIN_TRANSPORT", "gateway").strip().lower() or "gateway"
    if transport not in ("gateway", "okta_js"):
        raise ConfigError("SIGNIN_TRANSPORT must be 'gateway' or 'okta_js'")
    return SigninConfig(
        transport=transport,
        enumeration_mode=mode,
        transaction_ttl_seconds=_int("SIGNIN_TRANSACTION_TTL_SECONDS", 600, minimum=60),
        activation_ttl_seconds=_int("SIGNIN_ACTIVATION_TTL_SECONDS", 1800, minimum=60),
        replace_passkey_ttl_seconds=_int("SIGNIN_REPLACE_PASSKEY_TTL_SECONDS", 300, minimum=60),
        max_code_attempts=_int("SIGNIN_MAX_CODE_ATTEMPTS", 3),
        resend_cooldown_seconds=_int("SIGNIN_RESEND_COOLDOWN_SECONDS", 30, minimum=0),
        reference_prefix=os.getenv("SIGNIN_REFERENCE_PREFIX") or "MCK-AUTH",
        staff_email_domains=frozenset(
            d.strip().lower().lstrip("@")
            for d in os.getenv("STAFF_EMAIL_DOMAINS", "").split(",")
            if d.strip()
        ),
        staff_signin_url=_staff_signin_url(),
        invitation_service_url=_invitation_service_url(),
        invitation_service_api_key=os.getenv("INVITATION_SERVICE_API_KEY", "").strip(),
    )


def ensure_okta_js_compatible(config: SigninConfig, *, dpop_enabled: bool) -> None:
    """Refuse to boot okta_js with DPoP: the interaction-code redemption sends no DPoP proof.

    The hosted callback honours OKTA_DPOP_ENABLED; /auth/signin/okta/complete does not,
    so tokens would come back unusable (or the exchange would fail). Gateway transport
    is unaffected.
    """
    if config.transport == "okta_js" and dpop_enabled:
        raise ConfigError(
            "SIGNIN_TRANSPORT=okta_js does not support OKTA_DPOP_ENABLED=true; "
            "turn DPoP off or use the gateway transport"
        )
