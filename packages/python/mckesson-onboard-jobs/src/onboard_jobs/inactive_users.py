"""The first job: list the users who have not signed in for ``INACTIVE_USER_DAYS`` days.

The job only reports. Nobody is deactivated here: Sales Ops or the Onboarding team read the report
and deactivate (user-service ``DELETE /users/{uid}``, which keeps the account).

A user is listed when their account is ``active`` or ``invited`` and the moment they have been idle
since is older than the limit. That moment is the last sign-in, or the creation of the account for a
user who never signed in: a new account is not listed on day one, and an invitation that was never
accepted is listed once it is as old as the limit. ``disabled`` users are already deactivated and
``pending_approval`` ones have not been invited, so neither is listed.

Each run writes its own rows (``onboard.inactive_user_report_item``, tied to the run), so a report
is what the job saw at that time. The rows of runs older than ``INACTIVE_REPORT_KEEP_DAYS`` are
deleted first, so the table holds a bounded number of reports. Both statements run in one
transaction, and the rows are written by one ``INSERT ... SELECT``: no user data passes through the
job or its log.

The runner's database connection stops a statement after 30 seconds, which is right for a request
and too short for a scan of every user; this transaction gives itself ``STATEMENT_TIMEOUT_MS`` per
statement (``SET LOCAL`` semantics: it ends with the transaction). The two statements together
(the delete and the insert) must fit in the activity's 14-minute budget: 2 x 6 minutes.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any, cast

from mckesson_db.constants import UserStatus
from mckesson_db.models import InactiveUserReportItem, JobRun, User
from sqlalchemy import CursorResult, DateTime, Integer, delete, func, insert, literal, select, text
from sqlalchemy import cast as sql_cast

from onboard_jobs.runner import JobContext
from onboard_jobs.settings import inactive_days, report_keep_days

NAME = "inactive_users"
LISTED_STATUSES = (UserStatus.ACTIVE, UserStatus.INVITED)
STATEMENT_TIMEOUT_MS = 6 * 60 * 1000
_SECONDS_PER_DAY = 86400


def _rows(result: Any) -> int:
    """How many rows a statement without RETURNING changed."""
    return cast("CursorResult[Any]", result).rowcount


async def run(ctx: JobContext) -> Mapping[str, int]:
    days = inactive_days(ctx.env)
    keep = report_keep_days(ctx.env)
    try:
        cutoff = ctx.now - timedelta(days=days)
        prune_before = ctx.now - timedelta(days=keep)
    except OverflowError:  # a limit reaching before year 1: nobody has been idle that long
        return {"days": days, "listed": 0, "pruned": 0}

    now = literal(ctx.now, DateTime(timezone=True))
    since = func.coalesce(User.last_login_at, User.created_at)
    whole_days = sql_cast(
        func.floor(func.extract("epoch", now - since) / _SECONDS_PER_DAY), Integer
    )
    listing = select(
        literal(ctx.run_uid, InactiveUserReportItem.job_run_uid.type),
        User.uid,
        User.status,
        since,
        whole_days,
    ).where(User.status.in_(LISTED_STATUSES), since < cutoff)
    earlier_runs = select(JobRun.uid).where(
        JobRun.job_name == NAME, JobRun.started_at < prune_before
    )

    async with ctx.factory() as db:
        # is_local = true: the setting ends with this transaction and touches no other statement
        await db.execute(
            text("SELECT set_config('statement_timeout', :ms, true)"),
            {"ms": str(STATEMENT_TIMEOUT_MS)},
        )
        pruned = await db.execute(
            delete(InactiveUserReportItem).where(
                InactiveUserReportItem.job_run_uid.in_(earlier_runs)
            )
        )
        written = await db.execute(
            insert(InactiveUserReportItem).from_select(
                ["job_run_uid", "user_uid", "user_status", "inactive_since", "days_inactive"],
                listing,
            )
        )
        counts = {"days": days, "listed": _rows(written), "pruned": _rows(pruned)}
        await db.commit()
    return counts
