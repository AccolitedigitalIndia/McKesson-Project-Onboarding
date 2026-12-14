"""onboard.user_credential: a password for the dev/QA-only sign-in (PWLOGIN_0001)"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from mckesson_db.base import Base, StandardColumns, retention_days_check
from mckesson_db.constants import SCHEMA


class UserCredential(StandardColumns, Base):
    """The password of a user who may sign in with an email and a password.

    Exists only where the migration ran: ``PWLOGIN_0001`` creates the table in the ``dev`` and
    ``qa`` environments and does nothing anywhere else, so in production there is no such table
    and nothing reads this model. Okta stays the identity provider everywhere.

    ``password_hash`` is an argon2id hash (never the password) and is NULL until the user has
    chosen one. ``answer_1_hash`` and ``answer_2_hash`` are argon2id hashes of the normalised
    answers that the first-time set-up asks for (the two questions are kept as typed by the
    person). ``dob_hash`` is no longer asked or read (PWLOGIN_0003); rows made before keep their
    value. ``failed_attempts``/``locked_until`` (sign-in) and
    ``setup_failed_attempts``/``setup_locked_until`` (first-time set-up) implement the lockouts
    and are kept here, not in memory, so they hold across replicas and restarts.
    """

    __tablename__ = "user_credential"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # NULL until the user has chosen a password (first-time set-up, see the answer columns).
    password_hash: Mapped[str | None] = mapped_column(Text)
    dob_hash: Mapped[str | None] = mapped_column(Text)
    question_1: Mapped[str | None] = mapped_column(Text)
    answer_1_hash: Mapped[str | None] = mapped_column(Text)
    question_2: Mapped[str | None] = mapped_column(Text)
    answer_2_hash: Mapped[str | None] = mapped_column(Text)
    setup_failed_attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    setup_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    setup_last_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    failed_attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_uid", name="user_credential_user_uid_uk"),
        CheckConstraint("failed_attempts >= 0", name="failed_attempts"),
        CheckConstraint("setup_failed_attempts >= 0", name="setup_failed_attempts"),
        CheckConstraint(
            "password_hash IS NOT NULL OR (question_1 IS NOT NULL"
            " AND answer_1_hash IS NOT NULL AND question_2 IS NOT NULL"
            " AND answer_2_hash IS NOT NULL)",
            name="password_or_setup",
        ),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid"],
            [f"{SCHEMA}.user.uid"],
            name="user_credential_user_uid_fk",
            ondelete="CASCADE",
        ),
    )
