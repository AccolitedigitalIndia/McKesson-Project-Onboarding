"""How the runner secures its connection to the Temporal server (phase 8)."""

from pathlib import Path

import pytest
from temporalio.client import TLSConfig

from app.config import Settings
from app.temporal.client import tls_config


def test_the_local_dev_server_needs_no_tls() -> None:
    assert tls_config(Settings(database_url="postgresql://x/y")) is False


def test_tls_alone_uses_the_system_certificates() -> None:
    assert (
        tls_config(
            Settings(database_url="postgresql://x/y", temporal_tls=True, temporal_api_key="k")
        )
        is True
    )


def test_mutual_tls_reads_the_certificate_files(tmp_path: Path) -> None:
    for name, body in (("ca", b"CA"), ("crt", b"CRT"), ("key", b"KEY")):
        (tmp_path / name).write_bytes(body)
    config = tls_config(
        Settings(
            database_url="postgresql://x/y",
            temporal_tls=True,
            temporal_tls_ca_file=str(tmp_path / "ca"),
            temporal_tls_cert_file=str(tmp_path / "crt"),
            temporal_tls_key_file=str(tmp_path / "key"),
        )
    )
    assert isinstance(config, TLSConfig)
    assert (config.server_root_ca_cert, config.client_cert, config.client_private_key) == (
        b"CA",
        b"CRT",
        b"KEY",
    )


def test_a_certificate_without_its_key_is_refused() -> None:
    with pytest.raises(ValueError, match="go together"):
        tls_config(
            Settings(
                database_url="postgresql://x/y", temporal_tls=True, temporal_tls_cert_file="c.pem"
            )
        )


def test_the_api_key_is_not_in_the_settings_repr() -> None:
    assert "secret-key" not in repr(
        Settings(database_url="postgresql://x/y", temporal_api_key="secret-key")
    )
