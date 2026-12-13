"""Delete dead sessions. Run it on a schedule: ``python -m session_core.purge``.

A user who closes the tab never presents the cookie again, so nothing else removes their row, and
the row holds an encrypted Okta refresh token. A session is dead when it is past its maximum life or
has been idle for longer than the idle timeout.

Configuration (environment): ``DATABASE_URL`` (required), the session settings of
``SessionPolicy`` (the idle timeout must match the backend's), and ``SESSION_PURGE_BATCH`` (default
500: rows deleted per statement, so a large backlog is cleared in short transactions).

Exit codes: 0 done, 1 the purge failed (the error is logged), 2 the configuration is wrong.
Safe to run twice at once: overlapping runs skip rows the other one has locked.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from mckesson_db import create_db_engine, create_session_factory
from mckesson_logging import configure_logging, get_logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_core.errors import AuthConfigError
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore

log = get_logger(__name__)

DEFAULT_BATCH = 500


async def purge_all(
    factory: async_sessionmaker[AsyncSession],
    policy: SessionPolicy,
    *,
    batch: int = DEFAULT_BATCH,
    clock: Callable[[], datetime] | None = None,
) -> int:
    """Delete every dead session, ``batch`` rows per transaction. Returns how many were deleted."""
    started = time.monotonic()
    total = 0
    while True:
        now = (clock or (lambda: datetime.now(UTC)))()
        async with factory() as db:
            deleted = await DbSessionStore(db).delete_expired(now, batch, now - policy.idle_timeout)
            await db.commit()
        total += deleted
        if deleted < batch:
            break
    log.info(
        "sessions_purged", count=total, batch_size=batch, duration_ms=_ms(started), outcome="ok"
    )
    return total


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def main(environ: Mapping[str, str] | None = None) -> int:
    configure_logging()
    env = os.environ if environ is None else environ
    url = env.get("DATABASE_URL", "").strip()
    if not url:
        log.error("session_purge_not_configured", missing="DATABASE_URL")
        return 2
    try:
        policy = SessionPolicy.from_env(env)
        batch = int(env.get("SESSION_PURGE_BATCH", "").strip() or DEFAULT_BATCH)
        if batch <= 0:
            raise ValueError("SESSION_PURGE_BATCH must be above zero")
    except (AuthConfigError, ValueError) as error:
        log.error("session_purge_not_configured", error=type(error).__name__)
        return 2

    async def run() -> int:
        engine = create_db_engine(
            url, application_name="session-purge", pool_size=1, max_overflow=0
        )
        try:
            return await purge_all(create_session_factory(engine), policy, batch=batch)
        finally:
            await engine.dispose()

    try:
        asyncio.run(run())
    except Exception:  # a scheduled job: log it and fail the run, never swallow it
        log.exception("session_purge_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
