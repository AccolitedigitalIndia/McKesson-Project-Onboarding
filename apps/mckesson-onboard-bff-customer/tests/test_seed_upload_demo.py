"""The demo seed script must never run against a shared or deployed database."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "seed_upload_demo.py"


@pytest.fixture(scope="module")
def seed() -> ModuleType:
    # The script loads the developer's .env when it is imported: do it inside a copy of the
    # environment, so a real DATABASE_URL never leaks into the rest of the test run.
    with patch.dict(os.environ):
        spec = importlib.util.spec_from_file_location("seed_upload_demo", SCRIPT)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


LOCAL_URL = "postgresql://postgres:pw@localhost:5432/mck_wf_local"


@pytest.mark.parametrize("url", [LOCAL_URL, "postgresql+asyncpg://u:p@127.0.0.1/db"])
def test_local_environment_and_database_are_allowed(seed: ModuleType, url: str) -> None:
    assert seed.local_only_problem("local", url) is None
    assert seed.local_only_problem(" LOCAL ", url) is None


@pytest.mark.parametrize("environment", ["dev", "qa", "production", ""])
def test_a_deployed_environment_is_refused(seed: ModuleType, environment: str) -> None:
    assert "ENVIRONMENT" in seed.local_only_problem(environment, LOCAL_URL)


@pytest.mark.parametrize(
    "url", ["postgresql://u:p@db.postgres.database.azure.com/x", "postgresql://u:p@10.0.0.5/x"]
)
def test_a_remote_database_is_refused(seed: ModuleType, url: str) -> None:
    assert "host" in seed.local_only_problem("local", url)


def test_no_database_is_refused(seed: ModuleType) -> None:
    assert "DATABASE_URL" in seed.local_only_problem("local", None)
