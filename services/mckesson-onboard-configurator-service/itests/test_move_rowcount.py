"""approve and publish write nothing when the version is not in the state they move it from.

The routes lock the version's row first, so this cannot happen through them; the repository still
must not log an approval or move the current version when its UPDATE matched no row.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.configurator import ConfiguratorRepository
from itests.helpers import one


async def test_approve_and_publish_of_a_published_version_write_nothing(
    db: AsyncConnection,
) -> None:
    version = await one(
        db, "SELECT uid FROM config.workflow_version WHERE status = 'published' LIMIT 1"
    )
    log_before = await one(db, "SELECT count(*) FROM config.config_change_log")
    current_before = await one(
        db, "SELECT workflow_version_uid FROM config.workflow_current_version LIMIT 1"
    )
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = ConfiguratorRepository(session)
        assert await repo.approve(uuid.UUID(str(version))) is False
        assert await repo.publish(uuid.UUID(str(version)), {"x": 1}) is False
    assert await one(db, "SELECT count(*) FROM config.config_change_log") == log_before
    assert (
        await one(db, "SELECT workflow_version_uid FROM config.workflow_current_version LIMIT 1")
        == current_before
    )
    assert await one(db, f"SELECT status FROM config.workflow_version WHERE uid = '{version}'") == (
        "published"
    )
