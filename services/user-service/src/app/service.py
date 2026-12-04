"""Business logic between the user routes and ``UserRepository``.

Routes call this class, never the repository. Logging lives here, not in the repository. Database
rules surface as ``IntegrityError`` / ``LastTenantError`` and are mapped to HTTP errors by the
routes, because that mapping is HTTP-specific. Only ids and field names are logged, never values.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime

from mckesson_db.constants import UserStatus, UserType
from mckesson_db.models import User

from app.audit import changed_fields
from app.errors import InactiveDaysRequiredError
from app.repository import BounceOutcome, UserRepository
from app.schemas import InactiveUserReport, InactiveUserReportItem, UserCreate, UserOut

log = logging.getLogger("user_service")


class UserService:
    def __init__(self, repo: UserRepository, inactive_days_default: int | None = None) -> None:
        self._repo = repo
        self._inactive_days_default = inactive_days_default

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> User:
        user = await self._repo.create(data, actor)
        log.info("user_created user_uid=%s user_type=%s", user.uid, user.user_type)
        return user

    async def get(self, uid: uuid.UUID) -> User | None:
        return await self._repo.get(uid)

    async def list_users(
        self,
        *,
        tenant_uid: uuid.UUID | None,
        user_type: UserType | None,
        status: UserStatus | None,
        email: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[User], int]:
        return await self._repo.list_users(
            tenant_uid=tenant_uid,
            user_type=user_type,
            status=status,
            email=email,
            limit=limit,
            offset=offset,
        )

    async def update(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        user = await self._repo.update(uid, changes, actor)
        if user is not None and changes:  # an empty PATCH writes nothing worth an audit line
            log.info("user_updated user_uid=%s fields=%s", uid, changed_fields(changes))
        return user

    async def update_okta(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        user = await self._repo.update_okta(uid, changes, actor)
        if user is not None:
            log.info(
                "user_okta_details_updated user_uid=%s fields=%s", uid, changed_fields(changes)
            )
        return user

    async def set_status(
        self, uid: uuid.UUID, status: UserStatus, actor: uuid.UUID | None
    ) -> User | None:
        # The repository skips the write when the status already matches, so only log a real change.
        before = await self._repo.get(uid)
        if before is None:
            return None
        previous = before.status
        user = await self._repo.set_status(uid, status, actor)
        if user is not None and previous != status:
            log.info("user_status_changed user_uid=%s from=%s to=%s", uid, previous, status)
        return user

    async def add_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> User | None:
        user = await self._repo.add_tenant(uid, tenant_uid, actor)
        if user is not None:
            log.info("tenant_added user_uid=%s tenant_uid=%s", uid, tenant_uid)
        return user

    async def remove_tenant(self, uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        removed = await self._repo.remove_tenant(uid, tenant_uid)
        if removed:
            log.info("tenant_removed user_uid=%s tenant_uid=%s", uid, tenant_uid)
        return removed

    async def record_invitation_bounce(
        self,
        email: str,
        okta_event_id: str,
        occurred_at: datetime | None,
        actor: uuid.UUID | None,
    ) -> User | None:
        """``None`` when there is no pending invitation to mark (the route answers 404)."""
        user, outcome = await self._repo.mark_invitation_bounced(
            email, okta_event_id, occurred_at, actor
        )
        if user is None:
            return None
        if outcome is BounceOutcome.NO_ADDON_INFO:
            log.warning("invitation_bounce_not_recorded user_uid=%s reason=%s", user.uid, outcome)
            return None
        log.info("invitation_bounce_%s user_uid=%s", outcome, user.uid)
        return user

    async def clear_invitation_bounce(self, uid: uuid.UUID, actor: uuid.UUID | None) -> User | None:
        user = await self._repo.clear_invitation_bounce(uid, actor)
        if user is not None:
            log.info("invitation_bounce_cleared user_uid=%s", uid)
        return user

    async def list_inactive(
        self, *, days: int | None, user_type: UserType | None, limit: int, offset: int
    ) -> InactiveUserReport:
        """Active users with no sign-in for ``days`` days, longest-inactive first.

        ``days`` falls back to the configured window; with neither, raises
        ``InactiveDaysRequiredError`` (nothing is guessed).
        """
        if days is None:
            days = self._inactive_days_default
        if days is None:
            raise InactiveDaysRequiredError
        started = time.perf_counter()
        now = datetime.now(UTC)  # one instant for the cutoff and for every age in the report
        rows, total = await self._repo.list_inactive(
            days=days, user_type=user_type, limit=limit, offset=offset, now=now
        )
        log.info(
            "inactive_users_listed days=%s total=%s returned=%s duration_ms=%s",
            days,
            total,
            len(rows),
            round((time.perf_counter() - started) * 1000),
        )
        items = [
            InactiveUserReportItem(
                uid=user.uid,
                user_type=user.user_type,
                email=user.email,
                display_name=user.display_name,
                status=user.status,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
                inactive_since=since,
                days_inactive=(now - since).days,
                tenant_uids=UserOut.model_validate(user).tenant_uids,  # one ordering rule
            )
            for user, since in rows
        ]
        return InactiveUserReport(days=days, items=items, total=total, limit=limit, offset=offset)
