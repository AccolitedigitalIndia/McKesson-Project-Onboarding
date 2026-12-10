from __future__ import annotations

import base64
from collections.abc import Mapping

import pytest
from pydantic import BaseModel
from thirdparty_client.auth import apply_auth
from thirdparty_client.errors import ThirdPartyConfigError
from thirdparty_client.secrets import EnvSecretReader
from thirdparty_client.services import AuthType, ServiceConfig


class _Ctx(BaseModel):
    pass


def _config(auth: AuthType, ref: str | None = "vendor-a") -> ServiceConfig:
    return ServiceConfig(
        name="vendor_a",
        base_url="https://example.test",
        path="/x",
        method="GET",
        auth=auth,
        context_model=_Ctx,
        query_map={},
        credentials_ref=ref,
    )


class _Secrets:
    def __init__(self, values: Mapping[str, str]) -> None:
        self.values = values
        self.asked: list[str] = []

    def get(self, ref: str) -> Mapping[str, str]:
        self.asked.append(ref)
        return self.values


def test_none_adds_nothing_and_never_asks_for_secrets() -> None:
    secrets = _Secrets({})
    headers: dict[str, str] = {}
    apply_auth(_config(AuthType.NONE, None), headers, secrets)
    assert headers == {}
    assert secrets.asked == []


def test_none_works_without_a_secret_reader() -> None:
    headers: dict[str, str] = {}
    apply_auth(_config(AuthType.NONE, None), headers, None)
    assert headers == {}


def test_basic_sets_the_authorization_header() -> None:
    headers: dict[str, str] = {}
    secrets = _Secrets({"username": "user", "password": "pw"})
    apply_auth(_config(AuthType.BASIC), headers, secrets)
    expected = "Basic " + base64.b64encode(b"user:pw").decode()
    assert headers == {"Authorization": expected}
    assert secrets.asked == ["vendor-a"]


def test_api_key_uses_the_configured_header() -> None:
    headers: dict[str, str] = {}
    apply_auth(_config(AuthType.API_KEY), headers, _Secrets({"api_key": "k-123"}))
    assert headers == {"X-API-Key": "k-123"}


def test_a_secret_reader_is_required_when_the_service_needs_credentials() -> None:
    with pytest.raises(ThirdPartyConfigError, match="no secret reader"):
        apply_auth(_config(AuthType.BASIC), {}, None)


def test_missing_credential_fields_raise_without_echoing_values() -> None:
    with pytest.raises(ThirdPartyConfigError) as caught:
        apply_auth(_config(AuthType.BASIC), {}, _Secrets({"username": "only-user"}))
    assert "password" in str(caught.value)
    assert "only-user" not in str(caught.value)


def test_env_reader_reads_the_variables_for_the_reference() -> None:
    reader = EnvSecretReader(
        {
            "THIRDPARTY_VENDOR_A_USERNAME": "u",
            "THIRDPARTY_VENDOR_A_PASSWORD": "p",
            "THIRDPARTY_VENDOR_A_API_KEY": "k",
        }
    )
    assert reader.get("vendor-a") == {"username": "u", "password": "p", "api_key": "k"}


def test_env_reader_leaves_out_what_is_not_set() -> None:
    assert EnvSecretReader({"THIRDPARTY_VENDOR_A_API_KEY": "k"}).get("vendor-a") == {"api_key": "k"}


def test_env_reader_names_the_variable_when_nothing_is_set() -> None:
    with pytest.raises(ThirdPartyConfigError, match="THIRDPARTY_VENDOR_A_"):
        EnvSecretReader({}).get("vendor-a")
