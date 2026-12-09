"""DEMO ONLY terminal print of every Okta call (app/demo_print.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from app import demo_print
from app.main import create_app
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from tests.conftest import SettingsFactory

EMAIL = "dr.patel@example.com"
API_TOKEN = "test-token"  # what make_settings gives the Okta client
OKTA_USER = {
    "id": "00u1abc",
    "status": "STAGED",
    "created": "2026-11-22T10:00:00.000Z",
    "profile": {"login": EMAIL, "email": EMAIL, "firstName": "Dr", "lastName": "Patel"},
    "credentials": {"provider": {"type": "OKTA", "name": "OKTA"}},
}


def _okta(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/lifecycle/activate"):
        return httpx.Response(
            200,
            json={"activationToken": "SECRET-ACTIVATION-TOKEN", "activationUrl": "https://x/y"},
            headers={"Set-Cookie": "sid=SECRET-COOKIE"},
        )
    if request.method == "POST" and request.url.path == "/api/v1/users":
        return httpx.Response(200, json=OKTA_USER)
    return httpx.Response(200, json={"id": "00u1abc", "status": "STAGED"})


def _user_service(request: httpx.Request) -> httpx.Response:
    if request.method == "GET":
        return httpx.Response(200, json={"items": [], "total": 0})
    return httpx.Response(
        200 if request.method == "PATCH" else 201,
        json={
            "uid": "11111111-1111-1111-1111-111111111111",
            "user_type": "external",
            "tenant_uids": ["00000000-0000-0000-0000-000000000002"],
            "email": EMAIL,
            "display_name": "Dr Patel",
            "status": "invited",
            "created_at": "2026-11-20T10:00:00Z",
        },
    )


def _invite(make_settings: SettingsFactory, **overrides: Any) -> Any:
    app = create_app(
        make_settings(**overrides),
        okta_transport=httpx.MockTransport(_okta),
        user_service_transport=httpx.MockTransport(_user_service),
    )
    with TestClient(app) as client:
        return client.post(
            "/invitationService",
            json={"email": EMAIL, "tenant_uid": "00000000-0000-0000-0000-000000000002"},
        )


def test_every_okta_call_is_printed_with_its_request_and_response(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    response = _invite(make_settings, demo_print_okta_response=True)

    out = capsys.readouterr().out
    assert response.status_code == 202
    assert out.count("OKTA CALL (demo)") == 2  # create the user, then activate (send the email)
    assert "POST https://okta.test/api/v1/users?activate=false" in out
    assert "POST https://okta.test/api/v1/users/00u1abc/lifecycle/activate?sendEmail=true" in out
    assert "--- REQUEST ---" in out and "--- RESPONSE ---" in out
    assert "HTTP 200 OK" in out
    # The whole exchange is visible: the request body we sent and the profile Okta answered with.
    assert out.count(f'"login": "{EMAIL}"') == 2
    assert '"id": "00u1abc"' in out and '"status": "STAGED"' in out
    assert '"firstName": "Dr"' in out


def test_the_same_blocks_are_written_to_a_file_for_a_second_window(
    make_settings: SettingsFactory,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "okta-demo-calls.txt"
    monkeypatch.setattr(demo_print, "DEMO_FILE", target)

    _invite(make_settings, demo_print_okta_response=True)

    written = target.read_text(encoding="utf-8")
    assert written.count("OKTA CALL (demo)") == 2
    assert "POST https://okta.test/api/v1/users?activate=false" in written
    assert API_TOKEN not in written and "SECRET-ACTIVATION-TOKEN" not in written
    assert "OKTA CALL (demo)" in capsys.readouterr().out  # and still printed to the terminal


def test_a_failing_file_write_never_breaks_the_invitation(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    monkeypatch.setattr(demo_print, "DEMO_FILE", blocker / "nested" / "calls.txt")  # cannot mkdir

    assert _invite(make_settings, demo_print_okta_response=True).status_code == 202


def test_credentials_are_never_printed(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    _invite(make_settings, demo_print_okta_response=True)

    out = capsys.readouterr().out
    assert out.count("OKTA CALL (demo)") == 2
    assert '"authorization": "***"' in out
    for secret in (API_TOKEN, "SSWS", "SECRET-ACTIVATION-TOKEN", "SECRET-COOKIE", "https://x/y"):
        assert secret not in out


def test_nothing_is_printed_by_default(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    _invite(make_settings)

    assert "OKTA CALL" not in capsys.readouterr().out


def _pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def test_the_flag_is_ignored_outside_a_local_environment(
    make_settings: SettingsFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    _invite(
        make_settings,
        demo_print_okta_response=True,
        environment="production",
        internal_api_key="k",
        okta_api_token=None,
        okta_client_id="0oa1",
        okta_private_key=_pem(),  # the provider checks the key when the app starts
    )

    assert "OKTA CALL" not in capsys.readouterr().out


def test_mask_json_hides_secret_fields_at_any_depth() -> None:
    assert demo_print.mask_json(
        {"a": {"activationToken": "t", "ok": 1}, "list": [{"password": "p", "keep": "v"}]}
    ) == {"a": {"activationToken": "***", "ok": 1}, "list": [{"password": "***", "keep": "v"}]}
