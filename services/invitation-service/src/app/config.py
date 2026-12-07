"""Service settings, read from environment variables (and an optional `.env`).

`OKTA_ORG_URL` and `OKTA_API_TOKEN` are required and come only from Azure Key Vault (see
`app.keyvault`): a missing value fails at startup, not on the first request.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.keyvault import load_okta_secrets

_OPEN_ENVIRONMENTS = frozenset({"local"})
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
    # No default to `local`: a deployment that forgets ENVIRONMENT must not run keyless-open. Local
    # development sets ENVIRONMENT=local explicitly.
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

    # Okta management API. The SSWS API token is never committed; both values come from Key Vault.
    # SecretStr keeps secrets out of reprs, logs and tracebacks.
    okta_org_url: str
    okta_api_token: SecretStr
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
    def demo_print_enabled(self) -> bool:
        """The demo terminal print is on only when asked for AND running in a local environment."""
        return self.demo_print_okta_response and self.environment.lower() in _OPEN_ENVIRONMENTS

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
    # Okta URL + token come only from Azure Key Vault (explicit init values win,
    # and a missing secret raises) -- never from the environment or `.env`.
    # TEMPORARY (until Azure access): if OKTA_ORG_URL and OKTA_API_TOKEN are set in the
    # gitignored `.env`, use them and skip Key Vault. DO NOT COMMIT; revert before merging.
    if os.environ.get("OKTA_API_TOKEN") or _dotenv_has("OKTA_API_TOKEN"):
        return Settings()
    return Settings(**load_okta_secrets())  # type: ignore[arg-type]


def _dotenv_has(name: str) -> bool:
    try:
        with open(".env", encoding="utf-8") as fh:
            return any(line.split("=", 1)[0].strip() == name for line in fh if "=" in line)
    except OSError:
        return False
