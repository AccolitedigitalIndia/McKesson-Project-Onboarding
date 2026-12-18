"""The first job: list the users who have not signed in for ``INACTIVE_USER_DAYS`` days.

The job only reports. Nobody is deactivated here: Sales Ops or the Onboarding team read the report
and deactivate (user-service ``DELETE /users/{uid}``, which keeps the account).

A user is listed when their account is ``active`` or ``invited`` and the moment they have been idle
since is older than the limit. That moment is the last sign-in, or the creation of the account for a
user who never signed in: a new account is not listed on day one, and an invitation that was never
accepted is listed once it is as old as the limit. ``disabled`` users are already deactivated and
``pending_approval`` ones have not been invited, so neither is listed.

Each run writes its own rows (``onboard.inactive_user_report_item``, tied to the run), so a report
is what the job saw at that time. The rows are written by one ``INSERT ... SELECT``: no user data
passes through the job or its log.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta

from mckesson_db.constants import UserStatus
from mckesson_db.models import InactiveUserReportItem, User
from sqlalchemy import DateTime, Integer, cast, func, insert, literal, select

from onboard_jobs.runner import JobContext
from onboard_jobs.settings import inactive_days

NAME = "inactive_users"
LISTED_STATUSES = (UserStatus.ACTIVE, UserStatus.INVITED)
_SECONDS_PER_DAY = 86400


async def run(ctx: JobContext) -> Mapping[str, int]:
    days = inactive_days(ctx.env)
    try:
        cutoff = ctx.now - timedelta(days=days)
    except OverflowError:  # a limit reaching before year 1: nobody has been idle that long
        return {"days": days, "listed": 0}

    now = literal(ctx.now, DateTime(timezone=True))
    since = func.coalesce(User.last_login_at, User.created_at)
    whole_days = cast(func.floor(func.extract("epoch", now - since) / _SECONDS_PER_DAY), Integer)
    listing = select(
        literal(ctx.run_uid, InactiveUserReportItem.job_run_uid.type),
        User.uid,
        User.status,
        since,
        whole_days,
    ).where(User.status.in_(LISTED_STATUSES), since < cutoff)

    async with ctx.factory() as db:
        written = await db.execute(
            insert(InactiveUserReportItem)
            .from_select(
                ["job_run_uid", "user_uid", "user_status", "inactive_since", "days_inactive"],
                listing,
            )
            .returning(InactiveUserReportItem.uid)
        )
        listed = len(written.all())
        await db.commit()
    return {"days": days, "listed": listed}
