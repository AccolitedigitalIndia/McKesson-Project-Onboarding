"""onboard.user_okta_status_event: the Okta lifecycle events applied to a user (MPL344-D1)"""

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
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import SCHEMA, OktaStatusEventOutcome, UserStatus


def _okta_status(column: str) -> str:
    allowed = (UserStatus.INVITED, UserStatus.ACTIVE, UserStatus.DISABLED)
    return f"{column} IN ({', '.join(repr(s.value) for s in allowed)})"


class UserOktaStatusEvent(StandardColumns, Base):
    """One row per Okta lifecycle event (activate, suspend, unsuspend, deactivate, delete) for an
    external user, received through bff-customer's Okta event hook.

    ``okta_event_id`` (Okta's event uuid) is unique, so a redelivered event is recognised and not
    applied twice. ``occurred_at`` is Okta's ``published`` time: the user's state follows the
    newest event by that time, not by arrival order; an older event is still recorded, with
    ``outcome`` ``superseded``. ``status_before`` / ``status_after`` are the OnBoard user status
    around the event, so the table is the user's history of Okta-driven transitions.

    ``okta_user_id`` is the Okta id the event named; it is kept here because a deleted Okta user's
    id is cleared from ``user_addon_info``.
    """

    __tablename__ = "user_okta_status_event"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    okta_event_id: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    okta_user_id: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    okta_status: Mapped[str | None] = mapped_column(Text)  # Okta's status after the event
    status_before: Mapped[str] = mapped_column(Text)
    status_after: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    # Set once the factor reset of a reactivation has been done (bff-customer): a redelivery of the
    # event then does not reset again, which would wipe a passkey the person has set up since.
    factors_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("okta_event_id", name="user_okta_status_event_okta_event_id_uk"),
        # an Okta lifecycle event never involves a user who is not yet invited (pending_approval)
        CheckConstraint(_okta_status("status_before"), name="status_before"),
        CheckConstraint(_okta_status("status_after"), name="status_after"),
        CheckConstraint(one_of("outcome", OktaStatusEventOutcome), name="outcome"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid"],
            [f"{SCHEMA}.user.uid"],
            name="user_okta_status_event_user_uid_fk",
            ondelete="CASCADE",
        ),
        Index("user_okta_status_event_user_uid_occurred_at_idx", "user_uid", "occurred_at"),
        Index("user_okta_status_event_okta_user_id_idx", "okta_user_id"),
    )
