"""Settings: a deployed server will not start without its secrets, and local-only things stay local."""

import json
import uuid

import pytest

from onboard_mcp.config import get_settings
from onboard_mcp.engine_tools import ENGINE_DIR, engine_available

KEY = "k" * 30
UID = "00000000-0000-0000-0000-00000000a1e0"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in ("ENVIRONMENT", "ONBOARD_MCP_SERVICE_KEY", "ONBOARD_MCP_CLIENT_TOKEN",
                 "ONBOARD_MCP_CLIENT_TOKENS", "ONBOARD_MCP_CLIENT_TOKENS",
                 "ONBOARD_MCP_DEFAULT_ACTOR", "ONBOARD_MCP_CATALOG_SERVICE_URL",
                 "ONBOARD_MCP_CATALOG_SERVICE_KEY", "ONBOARD_MCP_ENGINE_PATH"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_unset_environment_is_production_and_needs_both_secrets(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="ONBOARD_MCP_SERVICE_KEY"):
        get_settings()
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", KEY)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="ONBOARD_MCP_CLIENT_TOKENS"):
        get_settings()
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKENS", json.dumps({KEY: UID}))
    get_settings.cache_clear()
    s = get_settings()
    assert not s.is_local and s.client_tokens == {KEY: uuid.UUID(UID)} and s.service_key == KEY
    assert s.catalog_service_key == KEY  # the rule service serves the catalog


def test_one_shared_secret_is_refused_when_deployed(monkeypatch) -> None:
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", KEY)
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKEN", KEY)
    with pytest.raises(RuntimeError, match="only with ENVIRONMENT=local"):
        get_settings()


def test_a_shared_secret_and_person_credentials_cannot_both_be_set(monkeypatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKEN", KEY)
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKENS", json.dumps({"c" * 30: UID}))
    with pytest.raises(RuntimeError, match="both set"):
        get_settings()


def test_client_credentials_are_checked(monkeypatch) -> None:
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", KEY)
    for bad, match in (
        ("not json", "JSON object"),
        (json.dumps({"short": UID}), "at least"),
        (json.dumps({"c" * 30: "alex"}), "user uid"),
        (json.dumps({"c" * 30: UID, "d" * 30: UID}), "two credentials"),
    ):
        monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKENS", bad)
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match=match):
            get_settings()


def test_short_secrets_are_refused(monkeypatch) -> None:
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", "short")
    with pytest.raises(RuntimeError, match="at least"):
        get_settings()


def test_local_may_run_without_secrets(monkeypatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    s = get_settings()
    assert s.service_key == "" and s.client_token == "" and s.default_actor is None


def test_default_actor_is_local_only_and_a_uid(monkeypatch) -> None:
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", KEY)
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKENS", json.dumps({KEY: UID}))
    monkeypatch.setenv("ONBOARD_MCP_DEFAULT_ACTOR", UID)
    with pytest.raises(RuntimeError, match="only with ENVIRONMENT=local"):
        get_settings()
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    assert get_settings().default_actor == uuid.UUID(UID)
    monkeypatch.setenv("ONBOARD_MCP_DEFAULT_ACTOR", "alex")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="user uid"):
        get_settings()


def test_engine_path_is_not_read_from_the_environment(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("ONBOARD_MCP_ENGINE_PATH", str(tmp_path))
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert ENGINE_DIR.name == "rule-engine" and ENGINE_DIR != tmp_path


def test_engine_tools_are_offered_only_locally(monkeypatch) -> None:
    monkeypatch.setenv("ONBOARD_MCP_SERVICE_KEY", KEY)
    monkeypatch.setenv("ONBOARD_MCP_CLIENT_TOKENS", json.dumps({KEY: UID}))
    assert engine_available(get_settings()) is False
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    assert engine_available(get_settings()) is ENGINE_DIR.is_dir()
