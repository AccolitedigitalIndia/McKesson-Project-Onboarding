"""AC3 to AC7: who the inactivity job lists, with what, and that the limit is a setting.

Needs ``TEST_DATABASE_URL``; see test_runner.py.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from mckesson_db.models import InactiveUserReportItem
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from onboard_jobs import inactive_users
from onboard_jobs.runner import RunOutcome, run_job

pytestmark = pytest.mark.integration

Factory = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 18, 2, 0, tzinfo=UTC)
NINETY = {"INACTIVE_USER_DAYS": "90"}


def ago(days: int, extra: timedelta = timedelta()) -> datetime:
    return NOW - timedelta(days=days) - extra


async def make_user(
    factory: Factory,
    email: str,
    *,
    status: str = "active",
    last_login: datetime | None = None,
    created: datetime | None = None,
) -> uuid.UUID:
    async with factory() as db:
        uid = (
            await db.execute(
                text(
                    'INSERT INTO onboard."user" '
                    "(user_type, email, display_name, status, last_login_at, created_at) "
                    "VALUES ('internal', :email, :email, :status, :login, :created) RETURNING uid"
                ),
                {
                    "email": email,
                    "status": status,
                    "login": last_login,
                    "created": created or ago(400),
                },
            )
        ).scalar_one()
        await db.commit()
    return uuid.UUID(str(uid))


async def run(factory: Factory, env: dict[str, str]) -> RunOutcome:
    return await run_job(factory, inactive_users.NAME, inactive_users.run, env, clock=lambda: NOW)


async def listed(factory: Factory) -> dict[uuid.UUID, InactiveUserReportItem]:
    async with factory() as db:
        rows = await db.scalars(select(InactiveUserReportItem))
        return {row.user_uid: row for row in rows}


async def test_a_user_who_has_not_signed_in_for_91_days_is_listed(factory: Factory) -> None:
    stale = await make_user(factory, "stale@example.com", last_login=ago(91))
    recent = await make_user(factory, "recent@example.com", last_login=ago(10))

    outcome = await run(factory, NINETY)

    rows = await listed(factory)
    assert set(rows) == {stale}
    assert recent not in rows
    assert outcome.result == {"days": 90, "listed": 1, "pruned": 0}


async def test_each_row_has_the_last_sign_in_state_and_days(factory: Factory) -> None:
    uid = await make_user(factory, "stale@example.com", last_login=ago(120))

    await run(factory, NINETY)

    row = (await listed(factory))[uid]
    assert row.inactive_since == ago(120)
    assert row.days_inactive == 120
    assert row.user_status == "active"


async def test_the_boundary_is_exclusive_of_the_last_day(factory: Factory) -> None:
    exactly = await make_user(factory, "exactly@example.com", last_login=ago(90))
    over = await make_user(factory, "over@example.com", last_login=ago(90, timedelta(seconds=1)))

    await run(factory, NINETY)

    rows = await listed(factory)
    assert exactly not in rows
    assert rows[over].days_inactive == 90


async def test_a_user_who_never_signed_in_counts_from_the_creation_of_the_account(
    factory: Factory,
) -> None:
    new = await make_user(factory, "new@example.com", last_login=None, created=ago(5))
    old = await make_user(factory, "old@example.com", last_login=None, created=ago(200))

    await run(factory, NINETY)

    rows = await listed(factory)
    assert new not in rows
    assert rows[old].inactive_since == ago(200) and rows[old].days_inactive == 200


async def test_an_invitation_that_was_never_accepted_is_listed_with_its_state(
    factory: Factory,
) -> None:
    invited = await make_user(factory, "invited@example.com", status="invited", created=ago(100))

    await run(factory, NINETY)

    row = (await listed(factory))[invited]
    assert (row.user_status, row.days_inactive) == ("invited", 100)


async def test_a_deactivated_or_unapproved_user_is_not_listed(factory: Factory) -> None:
    await make_user(factory, "off@example.com", status="disabled", last_login=ago(300))
    await make_user(factory, "pending@example.com", status="pending_approval", created=ago(300))

    outcome = await run(factory, NINETY)

    assert await listed(factory) == {}
    assert outcome.result == {"days": 90, "listed": 0, "pruned": 0}


async def test_the_limit_is_a_setting(factory: Factory) -> None:
    uid = await make_user(factory, "mid@example.com", last_login=ago(45))

    await run(factory, NINETY)
    assert uid not in await listed(factory)

    outcome = await run(factory, {"INACTIVE_USER_DAYS": "30"})
    assert outcome.result == {"days": 30, "listed": 1, "pruned": 0}
    assert uid in await listed(factory)


async def test_a_missing_limit_fails_the_run_and_lists_nobody(factory: Factory) -> None:
    await make_user(factory, "stale@example.com", last_login=ago(300))

    outcome = await run(factory, {})

    assert outcome.error_type == "JobConfigError"
    assert await listed(factory) == {}


async def test_each_run_keeps_its_own_report(factory: Factory) -> None:
    uid = await make_user(factory, "stale@example.com", last_login=ago(120))

    first = await run(factory, NINETY)
    second = await run(factory, NINETY)

    async with factory() as db:
        runs = set(await db.scalars(select(InactiveUserReportItem.job_run_uid)))
    assert runs == {first.run_uid, second.run_uid}
    assert uid in await listed_by_run(factory, second.run_uid)


async def listed_by_run(factory: Factory, run_uid: uuid.UUID) -> set[uuid.UUID]:
    async with factory() as db:
        rows = await db.scalars(
            select(InactiveUserReportItem.user_uid).where(
                InactiveUserReportItem.job_run_uid == run_uid
            )
        )
        return set(rows)


async def test_reports_of_old_runs_are_deleted_and_recent_ones_are_kept(factory: Factory) -> None:
    uid = await make_user(factory, "stale@example.com", last_login=ago(200))
    keep_a_year = {**NINETY, "INACTIVE_REPORT_KEEP_DAYS": "365"}  # so the set-up runs prune nothing
    old = await run_job(
        factory, inactive_users.NAME, inactive_users.run, keep_a_year, clock=lambda: ago(45)
    )
    recent = await run_job(
        factory, inactive_users.NAME, inactive_users.run, keep_a_year, clock=lambda: ago(10)
    )
    assert uid in await listed_by_run(factory, old.run_uid)

    outcome = await run(factory, NINETY)  # the default keeps 30 days: the run of 45 days ago goes

    assert outcome.result is not None and outcome.result["pruned"] == 1
    assert await listed_by_run(factory, old.run_uid) == set()
    assert uid in await listed_by_run(factory, recent.run_uid)
    assert uid in await listed_by_run(factory, outcome.run_uid)


async def test_the_report_keeps_a_setting_for_how_long(factory: Factory) -> None:
    await make_user(factory, "stale@example.com", last_login=ago(120))
    old = await run_job(
        factory, inactive_users.NAME, inactive_users.run, NINETY, clock=lambda: ago(10)
    )

    await run(factory, {**NINETY, "INACTIVE_REPORT_KEEP_DAYS": "5"})

    assert await listed_by_run(factory, old.run_uid) == set()
