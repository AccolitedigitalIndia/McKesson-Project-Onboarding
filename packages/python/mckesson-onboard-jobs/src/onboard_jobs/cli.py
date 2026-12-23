"""``python -m onboard_jobs run <name>`` and ``python -m onboard_jobs list``.

What the scheduler starts. Configuration (environment): ``DATABASE_URL`` (required) and whatever the
job reads (``INACTIVE_USER_DAYS`` for ``inactive_users``).

Exit codes: 0 the run succeeded, 1 it failed (recorded in ``onboard.job_run`` and logged), 2 the
command or the database setting is wrong (nothing was run).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping, Sequence

from mckesson_db import create_db_engine, create_session_factory
from mckesson_db.constants import JobStatus
from mckesson_logging import configure_logging, get_logger

from onboard_jobs.registry import JOBS
from onboard_jobs.runner import RunOutcome, run_job

log = get_logger(__name__)


async def execute(database_url: str, name: str, env: Mapping[str, str]) -> RunOutcome:
    """Run the named job against the database."""
    engine = create_db_engine(
        database_url, application_name="onboard-jobs", pool_size=1, max_overflow=0
    )
    try:
        return await run_job(create_session_factory(engine), name, JOBS[name], env)
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m onboard_jobs")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="print the names of the jobs")
    run = commands.add_parser("run", help="run one job and record the run")
    run.add_argument("name", help="a name from `list`")
    return parser


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    configure_logging()
    env = os.environ if environ is None else environ
    args = _parser().parse_args(argv)
    if args.command == "list":
        sys.stdout.write("\n".join(sorted(JOBS)) + "\n")
        return 0

    name: str = args.name
    if name not in JOBS:
        log.error("job_not_found", job=name, known=sorted(JOBS), outcome="refused")
        return 2
    url = env.get("DATABASE_URL", "").strip()
    if not url:
        log.error("job_not_configured", job=name, missing="DATABASE_URL", outcome="refused")
        return 2
    try:
        outcome = asyncio.run(execute(url, name, env))
    except Exception:  # the database is down or the run could not be recorded: fail the run
        log.exception("job_run_not_recorded", job=name, outcome="failed")
        return 1
    return 0 if outcome.status is JobStatus.SUCCEEDED else 1
