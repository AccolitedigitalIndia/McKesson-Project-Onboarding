"""Settings: the connection from the environment, and the rules that keep clear text out of production."""

from __future__ import annotations

from pathlib import Path

import pytest

from mckesson_kafka import KafkaSettings

LOCAL = {"ENVIRONMENT": "local", "KAFKA_BOOTSTRAP_SERVERS": "broker:9092"}
SECURE = {
    "ENVIRONMENT": "dev",
    "KAFKA_BOOTSTRAP_SERVERS": "broker:9093",
    "KAFKA_SECURITY_PROTOCOL": "SSL",
}


def test_local_plaintext_is_the_default() -> None:
    settings = KafkaSettings.from_env(LOCAL)
    assert (settings.bootstrap_servers, settings.security_protocol) == ("broker:9092", "PLAINTEXT")
    assert settings.client_options() == {
        "bootstrap_servers": "broker:9092",
        "security_protocol": "PLAINTEXT",
    }


def test_bootstrap_servers_are_required() -> None:
    with pytest.raises(RuntimeError, match="KAFKA_BOOTSTRAP_SERVERS"):
        KafkaSettings.from_env({"ENVIRONMENT": "local"})


@pytest.mark.parametrize("environment", ["", "dev", "qa", "prod"])
@pytest.mark.parametrize("protocol", ["PLAINTEXT", "SASL_PLAINTEXT"])
def test_clear_text_is_refused_outside_local(environment: str, protocol: str) -> None:
    env = {**LOCAL, "ENVIRONMENT": environment, "KAFKA_SECURITY_PROTOCOL": protocol}
    with pytest.raises(RuntimeError, match="clear text"):
        KafkaSettings.from_env(env)


def test_an_unset_environment_counts_as_production() -> None:
    with pytest.raises(RuntimeError, match="clear text"):
        KafkaSettings.from_env({"KAFKA_BOOTSTRAP_SERVERS": "broker:9092"})


def test_an_unknown_protocol_is_refused() -> None:
    with pytest.raises(RuntimeError, match="one of"):
        KafkaSettings.from_env({**LOCAL, "KAFKA_SECURITY_PROTOCOL": "KERBEROS"})


def test_ssl_needs_no_credentials() -> None:
    options = KafkaSettings.from_env(SECURE).client_options()
    assert options["security_protocol"] == "SSL" and "ssl_context" in options


@pytest.mark.parametrize("mechanism", ["PLAIN", "scram-sha-256", "SCRAM-SHA-512"])
def test_sasl_ssl_with_a_supported_mechanism(mechanism: str) -> None:
    env = {
        **SECURE,
        "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
        "KAFKA_SASL_MECHANISM": mechanism,
        "KAFKA_SASL_USERNAME": "ingest",
        "KAFKA_SASL_PASSWORD": "pw",
    }
    options = KafkaSettings.from_env(env).client_options()
    assert options["sasl_mechanism"] == mechanism.upper()
    assert options["sasl_plain_username"] == "ingest" and "ssl_context" in options


@pytest.mark.parametrize("mechanism", ["", "OAUTHBEARER", "GSSAPI"])
def test_a_sasl_mechanism_that_is_not_supported_is_refused(mechanism: str) -> None:
    env = {**SECURE, "KAFKA_SECURITY_PROTOCOL": "SASL_SSL", "KAFKA_SASL_MECHANISM": mechanism}
    with pytest.raises(RuntimeError, match="KAFKA_SASL_MECHANISM"):
        KafkaSettings.from_env(env)


def test_sasl_needs_its_credentials() -> None:
    env = {**SECURE, "KAFKA_SECURITY_PROTOCOL": "SASL_SSL", "KAFKA_SASL_MECHANISM": "PLAIN"}
    with pytest.raises(RuntimeError, match="KAFKA_SASL_USERNAME"):
        KafkaSettings.from_env(env)


def test_the_secrets_are_not_in_the_repr() -> None:
    env = {
        **SECURE,
        "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
        "KAFKA_SASL_MECHANISM": "PLAIN",
        "KAFKA_SASL_USERNAME": "ingest",
        "KAFKA_SASL_PASSWORD": "s3cret-value",
    }
    assert "s3cret-value" not in repr(KafkaSettings.from_env(env))


def test_a_private_ca_and_a_client_certificate(tmp_path: Path) -> None:
    missing = {**SECURE, "KAFKA_SSL_CAFILE": str(tmp_path / "ca.pem")}
    with pytest.raises(RuntimeError, match="KAFKA_SSL_CAFILE"):
        KafkaSettings.from_env(missing)
    cert = tmp_path / "client.pem"
    cert.write_text("x")
    with pytest.raises(RuntimeError, match="go together"):
        KafkaSettings.from_env({**SECURE, "KAFKA_SSL_CERTFILE": str(cert)})


def test_ssl_files_need_a_tls_protocol(tmp_path: Path) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("x")
    with pytest.raises(RuntimeError, match="need KAFKA_SECURITY_PROTOCOL"):
        KafkaSettings.from_env({**LOCAL, "KAFKA_SSL_CAFILE": str(ca)})


def test_a_second_cluster_reads_its_own_prefix() -> None:
    env = {"ENVIRONMENT": "local", "KAFKA_EVENTS_BOOTSTRAP_SERVERS": "other:9092"}
    assert KafkaSettings.from_env(env, prefix="KAFKA_EVENTS_").bootstrap_servers == "other:9092"
