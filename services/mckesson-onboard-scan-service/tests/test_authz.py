"""The identity layer: no key, no scan. Deny by default."""

from __future__ import annotations

import pytest
from app.config import LOCAL_DEV_KEY, Settings
from app.main import create_app
from authz_core import assert_routes_declared
from fastapi.testclient import TestClient
from pydantic import ValidationError
from testing.helpers import FakeClamd, SettingsFactory

KEY = "k3y-" + "x" * 24


def _client(make_settings: SettingsFactory, **overrides: object) -> TestClient:
    return TestClient(create_app(make_settings(**overrides), clamd=FakeClamd()))  # type: ignore[arg-type]


def test_missing_key_is_401(make_settings: SettingsFactory) -> None:
    with _client(make_settings, internal_api_key=KEY) as client:
        assert client.post("/scan", content=b"x").status_code == 401


def test_wrong_key_is_401(make_settings: SettingsFactory) -> None:
    with _client(make_settings, internal_api_key=KEY) as client:
        response = client.post("/scan", content=b"x", headers={"X-API-Key": "nope"})
    assert response.status_code == 401
    assert KEY not in response.text


def test_right_key_is_allowed(make_settings: SettingsFactory) -> None:
    with _client(make_settings, internal_api_key=KEY) as client:
        response = client.post("/scan", content=b"x", headers={"X-API-Key": KEY})
    assert response.status_code == 200


def test_the_key_is_not_read_from_the_query_or_authorization(
    make_settings: SettingsFactory,
) -> None:
    with _client(make_settings, internal_api_key=KEY) as client:
        assert client.post(f"/scan?x-api-key={KEY}", content=b"x").status_code == 401
        bearer = {"Authorization": f"Bearer {KEY}"}
        assert client.post("/scan", content=b"x", headers=bearer).status_code == 401


@pytest.mark.parametrize("environment", ["local", "dev", "production"])
@pytest.mark.parametrize("key", [None, "", "  ", "too-short"])
def test_no_environment_starts_without_a_usable_key(environment: str, key: str | None) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment=environment, internal_api_key=key)  # type: ignore[call-arg, arg-type]


def test_the_public_local_key_works_only_locally(make_settings: SettingsFactory) -> None:
    make_settings(internal_api_key=LOCAL_DEV_KEY)
    with pytest.raises(ValidationError):
        make_settings(environment="dev", internal_api_key=LOCAL_DEV_KEY)


def test_health_is_public(make_settings: SettingsFactory) -> None:
    with _client(make_settings, internal_api_key=KEY) as client:
        assert client.get("/livez").status_code == 200


def test_every_route_declares_its_access(make_settings: SettingsFactory) -> None:
    app = create_app(make_settings(internal_api_key=KEY), clamd=FakeClamd())  # type: ignore[arg-type]
    assert_routes_declared(app, docs_ok=False)
