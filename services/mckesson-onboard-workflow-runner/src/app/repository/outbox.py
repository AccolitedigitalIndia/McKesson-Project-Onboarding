"""The outbox, seen from outside the executor: put a dead-lettered action back in the queue.

The executor (``executor/outbox.py``) owns claiming, sending and failing. This is the one thing a
person may do to a row afterwards. No function logs a payload (ADR-0005).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels import OUTBOX_CHANNEL
from app.repository.intake import SYSTEM


@dataclass(frozen=True)
class OutboxRef:
    uid: uuid.UUID
    onboarding_case_uid: uuid.UUID
    action_type: str
    status: str


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, uid: uuid.UUID) -> OutboxRef | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, onboarding_case_uid, action_type, status "
                    "FROM runtime.outbox_action WHERE uid = :u FOR UPDATE"
                ),
                {"u": uid},
            )
        ).first()
        return OutboxRef(*row) if row else None

    async def case_status(self, case_uid: uuid.UUID) -> str | None:
        return (
            await self.session.execute(
                text("SELECT status FROM runtime.onboarding_case WHERE uid = :u"),
                {"u": case_uid},
            )
        ).scalar_one_or_none()

    async def requeue(self, uid: uuid.UUID) -> None:
        """Back to ``pending`` with a clean count, so the executor sends it again, and wake an
        executor (delivered at commit). The row keeps its idempotency key, so sending it again
        does the work once."""
        await self.session.execute(
            text(
                "UPDATE runtime.outbox_action SET status = 'pending', retry_count = 0, "
                "last_error = NULL, claimed_at = NULL, claimed_by = NULL, "
                "updated_by = :sys WHERE uid = :u AND status = 'dead_letter'"
            ),
            {"u": uid, "sys": SYSTEM},
        )
        await self.session.execute(text("SELECT pg_notify(:ch, 'outbox')"), {"ch": OUTBOX_CHANNEL})
