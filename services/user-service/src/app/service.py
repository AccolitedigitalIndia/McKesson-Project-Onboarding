from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from mckesson_db.constants import UserType

from app.repository import UserRepository

log = logging.getLogger("user_service")


class UserService:
    """Business logic between the routes and the repository.

    Routes call this class, never the repository directly. Logging lives here, not in the
    repository.
    """

    def __init__(self, repo: UserRepository) -> None:
        self._repo = repo

    async def list_inactive(
        self, *, days: int, user_type: UserType | None, limit: int, offset: int
    ) -> dict[str, Any]:
        """Active users with no sign-in for ``days`` days, as an ``InactiveUserReport`` payload."""
        started = time.perf_counter()
        rows, total = await self._repo.list_inactive(
            days=days, user_type=user_type, limit=limit, offset=offset
        )
        log.info(
            "inactive_users_listed days=%s total=%s returned=%s duration_ms=%s",
            days,
            total,
            len(rows),
            round((time.perf_counter() - started) * 1000),
        )
        now = datetime.now(UTC)
        items = [
            {
                "uid": user.uid,
                "user_type": user.user_type,
                "email": user.email,
                "display_name": user.display_name,
                "status": user.status,
                "last_login_at": user.last_login_at,
                "created_at": user.created_at,
                "inactive_since": since,
                "days_inactive": (now - since).days,
                "tenant_uids": [
                    link.tenant_uid
                    for link in sorted(
                        user.tenant_links, key=lambda x: (x.created_at, x.tenant_uid)
                    )
                ],
            }
            for user, since in rows
        ]
        return {"days": days, "items": items, "total": total, "limit": limit, "offset": offset}
