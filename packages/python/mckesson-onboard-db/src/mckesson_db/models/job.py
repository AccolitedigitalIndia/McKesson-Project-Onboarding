"""onboard.job_run and onboard.inactive_user_report_item: scheduled jobs and their first report"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import SCHEMA, JobStatus


class JobRun(StandardColumns, Base):
    """One run of one scheduled job (``python -m onboard_jobs run <name>``).

    The row is written when the run starts (``running``) and closed when it ends (``succeeded`` or
    ``failed``). A failure keeps only ``error_type`` (the exception class): an exception message can
    carry personal data, the full trace is in the logs. ``result`` holds counts, never rows.
    """

    __tablename__ = "job_run"

    job_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'running'"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_type: Mapped[str | None] = mapped_column(Text)
    # none_as_null: no result is SQL NULL, not the JSON value null
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    __table_args__ = (
        CheckConstraint(one_of("status", JobStatus), name="status"),
        # a run that has ended has an end time, and only that run
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="finished"),
        # an error is recorded only for a failed run
        CheckConstraint("error_type IS NULL OR status = 'failed'", name="error"),
        retention_days_check(),
        Index("job_run_job_name_started_at_idx", "job_name", text("started_at DESC")),
    )


class InactiveUserReportItem(StandardColumns, Base):
    """A user the inactivity job listed in one run: the report's rows.

    ``user_status`` is the account state when the job ran (``active`` or ``invited``) and
    ``inactive_since`` the moment it has been idle since: the last sign-in, or the creation of the
    account for a user who never signed in (an invitation counts from when it was sent).
    ``days_inactive`` is whole days from ``inactive_since`` to the run's start. Deactivating a user
    does not touch these rows: they are what the job saw.
    """

    __tablename__ = "inactive_user_report_item"

    job_run_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_status: Mapped[str] = mapped_column(Text)
    inactive_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    days_inactive: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint("job_run_uid", "user_uid", name="inactive_user_report_item_run_user_uk"),
        CheckConstraint("days_inactive >= 0", name="days"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["job_run_uid"],
            [f"{SCHEMA}.job_run.uid"],
            name="inactive_user_report_item_job_run_uid_fk",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["user_uid"],
            [f"{SCHEMA}.user.uid"],
            name="inactive_user_report_item_user_uid_fk",
            ondelete="CASCADE",
        ),
        Index("inactive_user_report_item_user_uid_idx", "user_uid"),
    )
