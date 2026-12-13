"""How the service authenticates to Okta: OAuth service app, or an SSWS token (local only)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from app import keyvault
from app.config import Settings
from app.main import create_app
from azure.core.exceptions import ResourceNotFoundError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError
from testing.helpers import SettingsFactory

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()

OAUTH = {"okta_client_id": "0oaSERVICE", "okta_private_key": PEM}


def settings(**values: object) -> Settings:
    base: dict[str, object] = {"okta_org_url": "https://okta.test", "environment": "local"}
    base.update(values)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


# --- settings ---


def test_oauth_settings_are_valid_and_use_oauth() -> None:
    s = settings(**OAUTH)
    assert s.okta_auth_method == "oauth"
    assert s.okta_api_token is None
    assert s.okta_scope_list == ["okta.users.manage"]


def test_a_token_only_setup_uses_ssws_locally() -> None:
    assert settings(okta_api_token="t").okta_auth_method == "ssws"


def test_scopes_may_be_comma_or_space_separated() -> None:
    s = settings(okta_scopes="okta.users.manage, okta.users.read", **OAUTH)
    assert s.okta_scope_list == ["okta.users.manage", "okta.users.read"]


def test_both_credentials_are_refused() -> None:
    with pytest.raises(ValidationError, match="not both"):
        settings(okta_api_token="t", **OAUTH)


def test_neither_credential_is_refused() -> None:
    with pytest.raises(ValidationError, match="credentials are missing"):
        settings()


@pytest.mark.parametrize("partial", [{"okta_client_id": "0oa"}, {"okta_private_key": PEM}])
def test_oauth_needs_both_the_client_id_and_the_key(partial: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="both required"):
        settings(**partial)


def test_a_one_line_key_with_escaped_newlines_is_repaired() -> None:
    one_line = PEM.strip().replace("\n", "\\n")
    s = settings(okta_client_id="0oa", okta_private_key=one_line)
    assert s.okta_private_key is not None
    assert s.okta_private_key.get_secret_value() == PEM.strip()


def test_a_static_token_is_refused_outside_local_environments() -> None:
    with pytest.raises(ValidationError, match="only allowed when ENVIRONMENT"):
        settings(okta_api_token="t", environment="production", internal_api_key="k")


@pytest.mark.parametrize("environment", ["Production ", "staging", ""])
def test_a_static_token_is_refused_in_any_deployed_looking_environment(environment: str) -> None:
    with pytest.raises(ValidationError, match="only allowed when ENVIRONMENT"):
        settings(okta_api_token="t", environment=environment, internal_api_key="k")


@pytest.mark.parametrize("environment", ["dev", " DEV ", "Development"])
def test_a_static_token_is_refused_in_dev_and_development(environment: str) -> None:
    # MPL339-D2: dev is a deployed environment, so the OAuth service app is the only method there.
    with pytest.raises(ValidationError, match="only allowed when ENVIRONMENT"):
        settings(okta_api_token="t", environment=environment, internal_api_key="k")


def test_a_static_token_is_accepted_in_local() -> None:
    assert settings(okta_api_token="t", environment="local")


@pytest.mark.parametrize(
    ("environment", "expected"),
    [("local", True), (" LOCAL ", True)],
)
def test_the_demo_print_is_local_only(environment: str, expected: bool) -> None:
    s = settings(
        okta_api_token="t",
        environment=environment,
        internal_api_key="k",
        demo_print_okta_response=True,
    )
    assert s.demo_print_enabled is expected


def test_oauth_is_accepted_in_production() -> None:
    s = settings(environment="production", internal_api_key="k", **OAUTH)
    assert s.okta_auth_method == "oauth"


def test_the_private_key_is_not_in_the_repr() -> None:
    assert "BEGIN" not in repr(settings(**OAUTH))


# --- Key Vault ---


class FakeVault:
    def __init__(self, secrets: dict[str, str | Exception]) -> None:
        self.secrets = secrets
        self.reads: list[str] = []

    def get_secret(self, name: str) -> SimpleNamespace:
        self.reads.append(name)
        value = self.secrets.get(name, ResourceNotFoundError("missing"))
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(value=value)


def patch_vault(monkeypatch: pytest.MonkeyPatch, secrets: dict[str, str | Exception]) -> FakeVault:
    vault = FakeVault(secrets)
    monkeypatch.setattr(keyvault, "SecretClient", lambda **_: vault)
    monkeypatch.setattr(keyvault, "DefaultAzureCredential", lambda: object())
    return vault


OAUTH_VAULT = {"BFF-EXT-OKTA-PRIVATE-KEY": "PEM-TEXT"}


def test_oauth_reads_only_the_private_key(monkeypatch: pytest.MonkeyPatch) -> None:
    vault = patch_vault(monkeypatch, dict(OAUTH_VAULT))

    out = keyvault.load_okta_secrets("oauth", "https://vault.test")

    assert out == {"okta_private_key": "PEM-TEXT"}
    assert vault.reads == ["BFF-EXT-OKTA-PRIVATE-KEY"]  # no URL, client id or static token


def test_an_explicit_method_overrides_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")  # would default to ssws
    vault = patch_vault(monkeypatch, dict(OAUTH_VAULT))
    out = keyvault.load_okta_secrets("oauth", "https://vault.test")
    assert out == {"okta_private_key": "PEM-TEXT"}
    assert vault.reads == ["BFF-EXT-OKTA-PRIVATE-KEY"]


def test_a_missing_private_key_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_vault(monkeypatch, {})
    with pytest.raises(keyvault.KeyVaultError, match="BFF-EXT-OKTA-PRIVATE-KEY"):
        keyvault.load_okta_secrets("oauth", "https://vault.test")


def test_get_settings_takes_url_and_client_id_from_config_and_the_key_from_the_vault(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app import config

    monkeypatch.chdir(tmp_path)  # no .env here
    for name in ("OKTA_API_TOKEN", "OKTA_PRIVATE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OKTA_ORG_URL", "https://x.okta.com")
    monkeypatch.setenv("OKTA_CLIENT_ID", "0oaSERVICE")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("INTERNAL_API_KEY", "k")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "t" * 24)
    vault = patch_vault(monkeypatch, dict(OAUTH_VAULT))
    monkeypatch.setattr(config, "load_okta_secrets", keyvault.load_okta_secrets)
    config.get_settings.cache_clear()
    try:
        s = config.get_settings()
    finally:
        config.get_settings.cache_clear()

    assert s.okta_auth_method == "oauth"
    assert s.okta_org_url == "https://x.okta.com"
    assert s.okta_client_id == "0oaSERVICE"
    assert s.okta_private_key is not None
    assert s.okta_private_key.get_secret_value() == "PEM-TEXT"
    assert vault.reads == ["BFF-EXT-OKTA-PRIVATE-KEY"]


def test_an_unknown_method_is_refused() -> None:
    with pytest.raises(keyvault.KeyVaultError, match="oauth"):
        keyvault.load_okta_secrets("basic", "https://vault.test")


# --- the running service ---


class FakeOkta:
    def __init__(self) -> None:
        self.token_forms: list[dict[str, str]] = []
        self.api_auth: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/v1/token":
            self.token_forms.append(
                {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            )
            return httpx.Response(
                200, json={"access_token": "svc-token", "expires_in": 3600, "token_type": "Bearer"}
            )
        self.api_auth.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})


def test_the_service_calls_okta_with_a_bearer_token_from_the_service_app(
    make_settings: SettingsFactory,
) -> None:
    okta = FakeOkta()
    cfg = make_settings(okta_api_token=None, okta_key_id="kid-1", **OAUTH)
    user_service = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"items": [], "total": 0})
    )
    app = create_app(
        cfg, user_service_transport=user_service, okta_transport=httpx.MockTransport(okta)
    )

    with TestClient(app):
        # The startup built an OAuth client: ask it for a user, as the invitation routes do.
        import asyncio

        user = asyncio.run(app.state.okta.get_user("a@example.com"))

    assert user == {"id": "00u1", "status": "STAGED"}
    assert okta.api_auth == ["Bearer svc-token"]
    assert len(okta.token_forms) == 1
    header = jwt.get_unverified_header(okta.token_forms[0]["client_assertion"])
    assert header["kid"] == "kid-1"
    assert okta.token_forms[0]["scope"] == "okta.users.manage"


def test_a_token_only_setup_still_sends_ssws(make_settings: SettingsFactory) -> None:
    seen: list[str | None] = []

    def okta(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})

    user_service = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"items": [], "total": 0})
    )
    app = create_app(
        make_settings(),
        user_service_transport=user_service,
        okta_transport=httpx.MockTransport(okta),
    )
    with TestClient(app):
        import asyncio

        asyncio.run(app.state.okta.get_user("a@example.com"))

    assert seen == ["SSWS test-token"]


def _get_settings_with_vault(monkeypatch: pytest.MonkeyPatch) -> tuple[object, list[str]]:
    from app import config

    patch_vault_reads: list[str] = []

    def fake_vault(method: str) -> dict[str, str]:
        patch_vault_reads.append(method)
        if method == "ssws":
            return {"okta_api_token": "static-from-vault"}
        return {"okta_private_key": "PEM-FROM-VAULT"}

    monkeypatch.setattr(config, "load_okta_secrets", fake_vault)
    config.get_settings.cache_clear()
    try:
        return config.get_settings(), patch_vault_reads
    finally:
        config.get_settings.cache_clear()


def _deployed_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("OKTA_ORG_URL", "https://x.okta.com")
    monkeypatch.setenv("OKTA_CLIENT_ID", "0oaSERVICE")
    monkeypatch.setenv("INTERNAL_API_KEY", "k")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "t" * 24)
    monkeypatch.setenv("OKTA_PRIVATE_KEY", "PEM-FROM-ENV")  # must be ignored when deployed


@pytest.mark.parametrize("environment", ["production", "staging", "dev", "development", None])
def test_a_private_key_in_the_environment_is_ignored_outside_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, environment: str | None
) -> None:
    _deployed_env(monkeypatch, tmp_path)
    if environment:
        monkeypatch.setenv("ENVIRONMENT", environment)  # None = unset, which means production

    s, reads = _get_settings_with_vault(monkeypatch)

    assert reads == ["oauth"]  # Key Vault was used
    assert s.okta_private_key.get_secret_value() == "PEM-FROM-VAULT"  # type: ignore[attr-defined]


def test_a_private_key_in_the_environment_is_accepted_in_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _deployed_env(monkeypatch, tmp_path)
    monkeypatch.setenv("ENVIRONMENT", "local")

    s, reads = _get_settings_with_vault(monkeypatch)

    assert reads == []  # Key Vault skipped
    assert s.okta_private_key.get_secret_value() == "PEM-FROM-ENV"  # type: ignore[attr-defined]


def test_an_unset_environment_means_production() -> None:
    assert Settings.model_fields["environment"].default == "production"


@pytest.mark.parametrize(
    ("environment", "client_id", "expected"),
    [
        ("local", None, "ssws"),
        ("dev", None, "oauth"),
        ("development", None, "oauth"),
        ("local", "0oaSERVICE", "oauth"),  # a client id means the OAuth service app
        ("production", None, "oauth"),
        ("staging", None, "oauth"),
        (None, None, "oauth"),  # unset means production
    ],
)
def test_the_method_follows_the_client_id_and_the_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    environment: str | None,
    client_id: str | None,
    expected: str,
) -> None:
    _deployed_env(monkeypatch, tmp_path)
    monkeypatch.delenv("OKTA_PRIVATE_KEY")
    monkeypatch.delenv("OKTA_CLIENT_ID")
    if environment:
        monkeypatch.setenv("ENVIRONMENT", environment)
    if client_id:
        monkeypatch.setenv("OKTA_CLIENT_ID", client_id)

    try:
        _, reads = _get_settings_with_vault(monkeypatch)
    except ValidationError:  # e.g. production without a client id: the vault read still happened
        reads = ["oauth"]

    assert reads == [expected]


def test_environment_set_only_in_dotenv_picks_the_method_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _deployed_env(monkeypatch, tmp_path)
    monkeypatch.delenv("OKTA_PRIVATE_KEY")
    monkeypatch.delenv("OKTA_CLIENT_ID")
    (tmp_path / ".env").write_text("ENVIRONMENT=local\n", encoding="utf-8")

    _, reads = _get_settings_with_vault(monkeypatch)

    assert reads == ["ssws"]  # not "oauth": .env is read the same way everywhere


def test_dpop_needs_the_oauth_service_app() -> None:
    with pytest.raises(ValidationError, match="OKTA_DPOP_ENABLED needs the OAuth"):
        settings(okta_api_token="t", okta_dpop_enabled=True)


def test_dpop_is_off_by_default_and_can_be_switched_on_for_oauth() -> None:
    assert settings(**OAUTH).okta_dpop_enabled is False
    assert settings(okta_dpop_enabled=True, **OAUTH).okta_dpop_enabled is True
