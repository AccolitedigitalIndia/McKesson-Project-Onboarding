"""Service settings, read from environment variables (and an optional `.env`).

The Okta org URL and the credentials for its Management API are required, and a missing value
fails at startup, not on the first request. Only the secret comes from Azure Key Vault (see
`app.keyvault`): the OAuth private key, or the static token and URL in local development. The org
URL, client id and key id are plain configuration. Deployed, the service authenticates as an OAuth
service app (client id + private key), optionally with DPoP; a static SSWS API token, or a
credential in an environment variable instead of Key Vault, is accepted only when ENVIRONMENT is
local (dev is deployed).
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.keyvault import OPEN_ENVIRONMENTS, load_okta_secrets

# Where a static SSWS token is accepted. Keyless and demo print use KEYLESS_ENVIRONMENTS instead.
_OPEN_ENVIRONMENTS = OPEN_ENVIRONMENTS
# The only environment where a request without an API key configured is let through (a laptop).
# "dev" / "development" may be a deployed environment, so there the missing key refuses every call.
KEYLESS_ENVIRONMENTS = frozenset({"local"})


def normalised_environment(environment: str) -> str:
    return environment.strip().lower()


def key_is_configured(key: SecretStr | None) -> bool:
    """A key counts only when it holds something other than whitespace."""
    return key is not None and bool(key.get_secret_value().strip())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "invitation-service"
    # Unset means production (ADR-0007): a deployment that forgets it gets the strict rules and
    # must not run keyless-open. Local development sets ENVIRONMENT=local explicitly (see
    # .env.example).
    environment: str = "production"
    log_level: str = "info"
    log_format: Literal["json", "pretty"] = "json"

    # The user-service owns onboard.user. This service never touches the database: it creates
    # and looks up users through that service's HTTP API.
    user_service_url: str = "http://localhost:8003"
    user_service_timeout_seconds: float = Field(default=5.0, gt=0)
    # This service's own key at the user-service (the "invitation-service" entry of its
    # USER_SERVICE_TOKENS); sent as X-Service-Token.
    user_service_token: SecretStr | None = None

    # Okta management API. No credential is ever committed; the secret (the private key, or the
    # static token) comes from Key Vault, the org URL and client id from the environment. SecretStr
    # keeps secrets out of reprs, logs and tracebacks. Exactly one credential set is required:
    #  * OAuth service app (deployed): client id + private key (PEM), optional key id (`kid`),
    #    scopes and signing algorithm. The scopes must be granted in Okta, and the app's "Require
    #    DPoP header" setting must equal OKTA_DPOP_ENABLED.
    #  * SSWS API token (local development only).
    okta_org_url: str
    okta_api_token: SecretStr | None = None
    okta_client_id: str | None = None
    okta_private_key: SecretStr | None = None
    okta_key_id: str | None = None
    okta_scopes: str = "okta.users.manage"
    # Sender-constrain the OAuth access token (RFC 9449). Off by default; OAuth service app only.
    okta_dpop_enabled: bool = False
    okta_signing_alg: Literal["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"] = "RS256"
    okta_timeout_seconds: float = Field(default=10.0, gt=0)
    # Retries when Okta rate-limits (429), answers 5xx or times out, with a back-off. The total
    # wait is capped because a person is waiting on the invitation request.
    okta_max_retries: int = Field(default=3, ge=0, le=10)
    okta_retry_max_total_seconds: float = Field(default=10.0, ge=0)
    # Optional file that records what Okta answers to every call (status, error code and summary;
    # never the token, bodies or emails). Unset = stdout log only. Example: logs/okta-responses.log
    okta_response_log_file: str | None = None
    # Cold-storage archive of every Okta request and response (secrets masked; see
    # app/okta_archive.py). Off by default. When on, the account URL is required; auth is the
    # pod's managed identity (Storage Blob Data Contributor on the container), never a key.
    okta_archive_enabled: bool = False
    okta_archive_account_url: str | None = None  # https://<account>.blob.core.windows.net
    okta_archive_container: str | None = None  # required when enabled: no default name
    okta_archive_blob_tier: Literal["Hot", "Cool", "Cold"] = "Cold"
    okta_archive_queue_size: int = Field(default=1000, gt=0)
    # Mask emails, names and phones in stored bodies (ADR-0005: no personal data in logs). On unless
    # compliance approves storing them (decision D1).
    okta_archive_mask_pii: bool = True
    # Hosts archived besides Okta's own domains (*.okta.com, *.oktapreview.com, *.okta-emea.com) and
    # OKTA_ORG_URL's host: comma-separated, `*` wildcards allowed. Every httpx call to a listed
    # host is archived, whichever client makes it, so a new API is covered by adding its host here.
    okta_archive_extra_hosts: str = ""
    # DEMO ONLY: print a redacted copy of Okta's create-user response to the terminal (see
    # app/demo_print.py). Ignored unless ENVIRONMENT is local.
    demo_print_okta_response: bool = False

    # Shared secret the calling BFF sends as `X-API-Key`. Optional only when ENVIRONMENT is
    # exactly `local` (unset means production); anywhere else Settings refuses to load without a
    # non-empty one, because this service triggers real emails.
    internal_api_key: SecretStr | None = None
    # Serve /docs, /redoc and /openapi.json. They sit outside the interceptor, so off unless asked.
    enable_docs: bool = False

    @property
    def api_key_open(self) -> bool:
        """True only for an explicit local run with no key configured (empty or blank = none)."""
        return (
            not key_is_configured(self.internal_api_key)
            and normalised_environment(self.environment) in KEYLESS_ENVIRONMENTS
        )

    @property
    def okta_auth_method(self) -> Literal["oauth", "ssws"]:
        return "oauth" if self.okta_client_id else "ssws"

    @property
    def okta_scope_list(self) -> list[str]:
        return self.okta_scopes.replace(",", " ").split()

    @model_validator(mode="after")
    def _one_okta_credential(self) -> Settings:
        has_oauth = bool(self.okta_client_id) or self.okta_private_key is not None
        if self.okta_dpop_enabled and not has_oauth:
            raise ValueError("OKTA_DPOP_ENABLED needs the OAuth service app, not a static token")
        if has_oauth and self.okta_api_token is not None:
            raise ValueError("set the OAuth service app or OKTA_API_TOKEN, not both")
        if has_oauth:
            if not self.okta_client_id or self.okta_private_key is None:
                raise ValueError("OKTA_CLIENT_ID and OKTA_PRIVATE_KEY are both required")
            if not self.okta_scope_list:
                raise ValueError("OKTA_SCOPES must name at least one scope")
            # A key pasted into a one-line variable carries a literal backslash-n per line break.
            pem = self.okta_private_key.get_secret_value().strip()
            if "\\n" in pem:
                self.okta_private_key = SecretStr(pem.replace("\\n", "\n"))
        elif self.okta_api_token is None:
            raise ValueError("Okta credentials are missing: OAuth service app or OKTA_API_TOKEN")
        elif normalised_environment(self.environment) not in _OPEN_ENVIRONMENTS:
            # A static admin token must not run outside local development.
            raise ValueError(
                "a static OKTA_API_TOKEN is only allowed when ENVIRONMENT is one of "
                f"{', '.join(sorted(_OPEN_ENVIRONMENTS))}; use the OAuth service app"
            )
        return self

    @property
    def demo_print_enabled(self) -> bool:
        """The demo terminal print is on only when asked for AND running in a local environment."""
        return (
            self.demo_print_okta_response
            and normalised_environment(self.environment) in KEYLESS_ENVIRONMENTS
        )

    @model_validator(mode="after")
    def _api_key_outside_local(self) -> Settings:
        # This service triggers real emails, so it must never run open outside local development.
        # Same predicate as the runtime (`api_key_open`), so the two cannot drift.
        if not key_is_configured(self.internal_api_key) and not self.api_key_open:
            raise ValueError(
                "INTERNAL_API_KEY is required (non-empty) unless ENVIRONMENT is "
                f"{', '.join(sorted(KEYLESS_ENVIRONMENTS))}"
            )
        return self

    @model_validator(mode="after")
    def _archive_needs_an_account(self) -> Settings:
        if self.okta_archive_enabled:
            url = (self.okta_archive_account_url or "").strip().rstrip("/")
            if not url.startswith("https://"):
                raise ValueError(
                    "OKTA_ARCHIVE_ACCOUNT_URL must be an https:// URL when OKTA_ARCHIVE_ENABLED"
                )
            self.okta_archive_account_url = url
            container = (self.okta_archive_container or "").strip()
            if not container:
                raise ValueError(
                    "OKTA_ARCHIVE_CONTAINER must be set when OKTA_ARCHIVE_ENABLED "
                    "(the container the archive writes to)"
                )
            self.okta_archive_container = container
        return self

    @field_validator("okta_org_url")
    @classmethod
    def _okta_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith("https://"):
            raise ValueError("OKTA_ORG_URL must be an https:// URL")
        return value

    @field_validator("user_service_url")
    @classmethod
    def _user_service_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("USER_SERVICE_URL must be an http(s):// URL")
        return value


@lru_cache
def get_settings() -> Settings:
    # Only the Okta secret (the OAuth private key, or the SSWS token + URL locally) comes from
    # Azure Key Vault; the org URL, client id and key id are plain configuration read from the
    # environment or `.env`. Explicit init values win and a missing secret raises.
    # Local shortcut (until Azure access): a static OKTA_API_TOKEN, or OKTA_PRIVATE_KEY, in the
    # gitignored `.env` skips Key Vault. Only in the open environments; anywhere else (including
    # an unset ENVIRONMENT, which means production) the secret must come from Key Vault.
    open_environment = _is_open_environment()
    if open_environment and (_is_set("OKTA_API_TOKEN") or _is_set("OKTA_PRIVATE_KEY")):
        return Settings()
    # One rule picks the method (there is no setting for it): the OAuth service app when a client
    # id is configured or when running anywhere but a local environment, else the local SSWS token.
    method = "oauth" if _is_set("OKTA_CLIENT_ID") or not open_environment else "ssws"
    return Settings(**load_okta_secrets(method))  # type: ignore[arg-type]


def _is_open_environment() -> bool:
    """True when ENVIRONMENT (env var, else `.env`) names an open environment; unset is not."""
    value = os.environ.get("ENVIRONMENT", "").strip() or _dotenv_value("ENVIRONMENT")
    return value.lower() in _OPEN_ENVIRONMENTS


def _is_set(name: str) -> bool:
    return bool(os.environ.get(name)) or _dotenv_has(name)


def _dotenv_has(name: str) -> bool:
    try:
        with open(".env", encoding="utf-8") as fh:
            return any(line.split("=", 1)[0].strip() == name for line in fh if "=" in line)
    except OSError:
        return False


def _dotenv_value(name: str) -> str:
    try:
        with open(".env", encoding="utf-8") as fh:
            for line in fh:
                key, sep, value = line.partition("=")
                if sep and key.strip() == name:
                    return value.strip().strip("\"'")
    except OSError:
        pass
    return ""
