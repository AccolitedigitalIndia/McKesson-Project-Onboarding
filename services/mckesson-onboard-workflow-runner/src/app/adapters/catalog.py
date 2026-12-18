"""What the catalog says about an operation: may it be repeated, and how long may it take.

``config.adapter_operation`` holds ``idempotent`` and ``default_timeout`` per operation. The
executor reads them for each call, so changing a row changes the behaviour without a deploy.
An operation with no row is treated as not repeatable, with no timeout of its own (the executor's
send timeout still applies): the safe side for a call that may create something.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class OperationPolicy:
    idempotent: bool = False
    timeout_seconds: float | None = None


async def load_policy(session: AsyncSession, operation_key: str) -> OperationPolicy:
    adapter, _, operation = operation_key.partition(".")
    row = (
        await session.execute(
            text(
                "SELECT o.idempotent, EXTRACT(EPOCH FROM o.default_timeout) "
                "FROM config.adapter_operation o JOIN config.adapter a ON a.uid = o.adapter_uid "
                "WHERE a.adapter_key = :adapter AND o.operation_key = :operation"
            ),
            {"adapter": adapter, "operation": operation},
        )
    ).first()
    if row is None:
        return OperationPolicy()
    seconds = float(row[1]) if row[1] is not None and float(row[1]) > 0 else None
    return OperationPolicy(idempotent=bool(row[0]), timeout_seconds=seconds)
