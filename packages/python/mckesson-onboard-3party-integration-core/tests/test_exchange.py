"""What an exchange record keeps and what it removes."""

from __future__ import annotations

from integration_core.exchange import (
    MASK,
    MAX_BODY_BYTES,
    capture_body,
    is_secret_name,
    strip_secret_headers,
    strip_url_secrets,
)


def test_credential_headers_are_masked_and_others_kept() -> None:
    out = strip_secret_headers(
        {"Authorization": "Bearer abc", "X-Api-Key": "k", "Accept": "application/json"}
    )
    assert out == {"Authorization": MASK, "X-Api-Key": MASK, "Accept": "application/json"}


def test_secret_query_values_are_masked_and_others_kept() -> None:
    url = strip_url_secrets("https://v.example/api?number=1467949560&api_key=s3cret&version=2.1")
    assert "s3cret" not in url
    assert "number=1467949560" in url and "version=2.1" in url
    assert "api_key=***" in url


def test_a_url_without_a_query_is_unchanged() -> None:
    assert strip_url_secrets("https://v.example/api") == "https://v.example/api"


def test_secret_names() -> None:
    assert is_secret_name("client_secret") and is_secret_name("Set-Cookie")
    assert not is_secret_name("number") and not is_secret_name("Content-Type")


def test_no_body_is_none() -> None:
    assert capture_body(None) is None
    assert capture_body(b"") is None


def test_a_body_is_kept_as_text() -> None:
    assert capture_body('{"a": "é"}'.encode()) == '{"a":"é"}'


def test_a_large_body_is_cut_and_marked() -> None:
    out = capture_body(b'{"a":"' + b"x" * (MAX_BODY_BYTES + 10) + b'"}')
    assert out is not None and out.endswith("[truncated]")
    assert len(out) < MAX_BODY_BYTES + 50


def test_secret_fields_of_a_json_body_are_masked_at_any_depth() -> None:
    body = (
        b'{"access_token":"t0k","data":{"client_secret":"s","name":"x"},"items":[{"password":"p"}]}'
    )
    out = capture_body(body) or ""
    assert "t0k" not in out and '"s"' not in out and '"p"' not in out
    assert '"name":"x"' in out


def test_secret_fields_of_a_form_body_are_masked() -> None:
    out = capture_body(b"grant_type=client_credentials&client_secret=s3cret") or ""
    assert "s3cret" not in out and "grant_type=client_credentials" in out


def test_a_body_that_cannot_be_checked_is_not_kept() -> None:
    assert "secret" not in (capture_body(b"<xml><secret>s</secret></xml>") or "")


def test_bodies_can_be_left_out_and_capped_by_the_audit_settings() -> None:
    assert capture_body(b'{"a":1}', store=False) is None
    out = capture_body(b'{"a":"' + b"x" * 100 + b'"}', max_bytes=10) or ""
    assert out.endswith("...[truncated]") and len(out) < 40


def test_the_user_info_of_a_url_is_masked() -> None:
    url = strip_url_secrets("https://user:p4ss@v.example/api?number=1")
    assert "p4ss" not in url and "user" not in url
    assert url == "https://***@v.example/api?number=1"
