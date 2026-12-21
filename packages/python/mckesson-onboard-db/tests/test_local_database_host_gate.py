"""The password sign-in revisions act in ``local`` only against a local database host.

PWLOGIN_0001..0004 and WFRUNNER_0001 share one rule: ``dev`` and ``qa`` always act, ``local`` acts
only when the connection goes to loopback or to the Postgres Service of the local kind cluster, and
anything else (unset and production included) does nothing. No database needed: each revision is
loaded from its file and its ``runs_here`` / ``_host_if_local`` are called with fake values.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

_VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
_FILES = [
    "PWLOGIN_0001_user_credential.py",
    "PWLOGIN_0002_users.py",
    "PWLOGIN_0003_credential_without_dob.py",
    "PWLOGIN_0004_role_test_users.py",
    "WFRUNNER_0001_wf_runner_role.py",
]
_LOCAL_HOSTS = ["localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local"]
_REMOTE_HOSTS = [
    "db.example.com",
    "mckesson-dev.postgres.database.azure.com",
    "10.0.0.5",
    "postgres",  # the short name is not a local database: only the full Service name is accepted
    "localhost.example.com",
    "",
    None,
]


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name[:-3].lower(), _VERSIONS / name)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bind(host: str | None, query: dict[str, str] | None = None) -> Any:
    url = SimpleNamespace(host=host, query=query or {})
    return SimpleNamespace(engine=SimpleNamespace(url=url))


@pytest.mark.parametrize("name", _FILES)
@pytest.mark.parametrize("host", _LOCAL_HOSTS)
def test_local_acts_against_a_local_host(name: str, host: str) -> None:
    assert _load(name).runs_here({"ENVIRONMENT": "local"}, host=host) is True
    assert _load(name).runs_here({"ENVIRONMENT": " LOCAL "}, host=host.upper()) is True


@pytest.mark.parametrize("name", _FILES)
@pytest.mark.parametrize("host", _REMOTE_HOSTS)
def test_local_does_nothing_against_any_other_host(name: str, host: str | None) -> None:
    assert _load(name).runs_here({"ENVIRONMENT": "local"}, host=host) is False


@pytest.mark.parametrize("name", _FILES)
def test_local_without_a_host_does_nothing(name: str) -> None:
    assert _load(name).runs_here({"ENVIRONMENT": "local"}) is False


@pytest.mark.parametrize("name", _FILES)
@pytest.mark.parametrize("environment", ["dev", "qa", " DEV ", "Qa"])
@pytest.mark.parametrize("host", ["localhost", "db.example.com", None])
def test_dev_and_qa_act_whatever_the_host(name: str, environment: str, host: str | None) -> None:
    assert _load(name).runs_here({"ENVIRONMENT": environment}, host=host) is True


@pytest.mark.parametrize("name", _FILES)
@pytest.mark.parametrize("environment", ["prod", "production", "stage", "", "dev-qa", "local2"])
@pytest.mark.parametrize("host", ["localhost", "db.example.com"])
def test_anything_else_does_nothing_even_on_a_local_host(
    name: str, environment: str, host: str
) -> None:
    assert _load(name).runs_here({"ENVIRONMENT": environment}, host=host) is False


@pytest.mark.parametrize("name", _FILES)
def test_an_unset_environment_does_nothing(name: str) -> None:
    assert _load(name).runs_here({}, host="localhost") is False


@pytest.mark.parametrize("name", _FILES)
def test_the_host_is_read_from_the_connection_only_for_local(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    module = _load(name)
    module.op = SimpleNamespace(get_bind=lambda: _bind("db.example.com"))
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert module._host_if_local() == "db.example.com"
    assert module.runs_here(host=module._host_if_local()) is False
    module.op = SimpleNamespace(get_bind=lambda: _bind("localhost"))
    assert module.runs_here(host=module._host_if_local()) is True
    # dev, qa, unset and production never ask the connection
    module.op = SimpleNamespace(get_bind=lambda: pytest.fail("touched the db"))
    for value in ("dev", "qa", "prod", ""):
        monkeypatch.setenv("ENVIRONMENT", value)
        assert module._host_if_local() is None
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert module._host_if_local() is None


@pytest.mark.parametrize("name", _FILES)
def test_an_offline_run_without_a_connection_counts_as_not_local(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    module = _load(name)
    module.op = SimpleNamespace(get_bind=lambda: None)
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert module.runs_here(host=module._host_if_local()) is False


def test_a_local_run_against_a_remote_host_creates_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # End to end for PWLOGIN_0001: upgrade and downgrade issue no statement.
    statements: list[str] = []
    module = _load(_FILES[0])
    module.op = SimpleNamespace(get_bind=lambda: _bind("db.example.com"), execute=statements.append)
    monkeypatch.setenv("ENVIRONMENT", "local")
    module.upgrade()
    module.downgrade()
    assert statements == []


@pytest.mark.parametrize("name", _FILES)
@pytest.mark.parametrize("param", ["host", "hostaddr"])
def test_a_host_override_in_the_url_query_is_not_a_local_database(
    monkeypatch: pytest.MonkeyPatch, name: str, param: str
) -> None:
    # postgresql://localhost/db?host=shared.example connects to shared.example
    module = _load(name)
    module.op = SimpleNamespace(get_bind=lambda: _bind("localhost", {param: "shared.example"}))
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert module._host_if_local() is None
    assert module.runs_here(host=module._host_if_local()) is False


def test_the_five_copies_of_the_gate_do_not_drift() -> None:
    import inspect

    modules = [_load(name) for name in _FILES]
    assert len({m.LOCAL_DATABASE_HOSTS for m in modules}) == 1
    for helper in ("runs_here", "_host_if_local"):
        assert len({inspect.getsource(getattr(m, helper)) for m in modules}) == 1, helper
