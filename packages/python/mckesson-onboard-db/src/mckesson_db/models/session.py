"""onboard.user_session: a signed-in session"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import BYTEA, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mckesson_db.base import Base, StandardColumns, retention_days_check
from mckesson_db.constants import SCHEMA


class UserSession(StandardColumns, Base):
    """One row per signed-in session, for a user of any type.

    The browser holds a random secret; only its SHA-256 (``token_hash``) is stored, so a leaked
    table does not hand out live sessions. Ending a session (sign-out, group removed, user disabled)
    deletes the row: the table keeps no history, the audit events do.

    What a user may do is not stored here: permissions come from the user's ``user_group`` roles
    (internal staff, assigned in the portal) or the user's role (external users), and the tenants
    from ``user_tenant``; both are read on every call so a change applies at once.

    ``idp_refresh_token_enc`` is the Okta refresh token, encrypted by the application before it is
    written; the database never sees the plaintext.
    """

    __tablename__ = "user_session"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    token_hash: Mapped[bytes] = mapped_column(BYTEA)
    idp_issuer: Mapped[str] = mapped_column(Text)
    idp_session_id: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    role_refreshed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    idp_refresh_token_enc: Mapped[bytes | None] = mapped_column(BYTEA)
    # The staff role whose dashboard the person works in (None: their highest-priority role). Only
    # a selector among roles they hold, checked on every call; it grants nothing.
    view_role: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("token_hash", name="user_session_token_hash_uk"),
        CheckConstraint("expires_at > created_at", name="expiry"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid"],
            [f"{SCHEMA}.user.uid"],
            name="user_session_user_uid_fk",
            ondelete="CASCADE",
        ),
        Index("user_session_user_uid_idx", "user_uid"),
        Index("user_session_expires_at_idx", "expires_at"),
    )
