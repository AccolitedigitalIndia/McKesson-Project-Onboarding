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
    assert capture_body('{"a": "é"}'.encode()) == '{"a": "é"}'


def test_a_large_body_is_cut_and_marked() -> None:
    out = capture_body(b"x" * (MAX_BODY_BYTES + 10))
    assert out is not None and out.endswith("[truncated]")
    assert len(out) < MAX_BODY_BYTES + 50
