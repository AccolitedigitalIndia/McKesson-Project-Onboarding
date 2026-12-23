"""The jobs that can be run by name. A new job is one function and one line here."""

from __future__ import annotations

from collections.abc import Mapping

from onboard_jobs import inactive_users
from onboard_jobs.runner import Job

JOBS: Mapping[str, Job] = {
    inactive_users.NAME: inactive_users.run,
}
