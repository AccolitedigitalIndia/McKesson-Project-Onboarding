"""The command line: exit codes and what is refused before anything runs. No database."""

from __future__ import annotations

import uuid
from collections.abc import Mapping

import pytest
from mckesson_db.constants import JobStatus

from onboard_jobs import cli
from onboard_jobs.runner import RunOutcome

DB = {"DATABASE_URL": "postgresql://user:pw@localhost/none"}


def test_list_prints_the_jobs(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["list"], {}) == 0
    assert capsys.readouterr().out.split() == ["inactive_users"]


def test_an_unknown_job_is_refused_before_it_runs() -> None:
    assert cli.main(["run", "no_such_job"], DB) == 2


def test_a_missing_database_setting_is_refused_before_it_runs() -> None:
    assert cli.main(["run", "inactive_users"], {}) == 2


def test_a_succeeded_run_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(url: str, name: str, env: Mapping[str, str]) -> RunOutcome:
        return RunOutcome(uuid.uuid4(), JobStatus.SUCCEEDED, result={"listed": 0})

    monkeypatch.setattr(cli, "execute", fake)
    assert cli.main(["run", "inactive_users"], DB) == 0


def test_a_failed_run_exits_one(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(url: str, name: str, env: Mapping[str, str]) -> RunOutcome:
        return RunOutcome(uuid.uuid4(), JobStatus.FAILED, error_type="JobConfigError")

    monkeypatch.setattr(cli, "execute", fake)
    assert cli.main(["run", "inactive_users"], DB) == 1


def test_a_run_that_could_not_be_recorded_exits_one(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(url: str, name: str, env: Mapping[str, str]) -> RunOutcome:
        raise ConnectionError("database down")

    monkeypatch.setattr(cli, "execute", fake)
    assert cli.main(["run", "inactive_users"], DB) == 1
