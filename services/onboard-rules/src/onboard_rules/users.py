"""Who a request is made by, as a row of onboard."user".

The config tables record who made each change as a uuid (``created_by``, ``approved_by``), so the
X-Actor header must name a user that exists. It is matched by email, case-insensitively, against
active users. Names are read back only to show them in responses; they are never logged.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from mckesson_db.constants import UserStatus
from mckesson_db.models import User
from sqlalchemy import func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Actor:
    uid: uuid.UUID  # onboard."user".uid: recorded on every change
    name: str  # display name, for responses only
    role: str


def find_user_by_email(session: Session, email: str) -> User | None:
    return session.scalar(
        select(User).where(
            func.lower(User.email) == email.strip().lower(),
            User.status == UserStatus.ACTIVE,
        )
    )


def display_names(session: Session, uids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {uid for uid in uids if uid is not None}
    if not wanted:
        return {}
    rows = session.execute(select(User.uid, User.display_name).where(User.uid.in_(wanted)))
    return {uid: name for uid, name in rows}
