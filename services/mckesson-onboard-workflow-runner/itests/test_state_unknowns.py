"""What the evaluation does when the configurator-service does not know something the case uses.

The state the controller DECIDES on (``ViewRepository.state``) must not silently lose a value or a
step: it raises ``ConfigUnavailable`` (503, tried again, never counted as an attempt). A screen
(``account_values``, ``step_instances``) still shows what it can, and logs the loss. Uses the
fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.config_client import ConfigUnavailable, StepInfo
from app.config_client import current as current_catalog
from app.config_client import use as use_catalog
from app.repository.tasks import TaskRepository
from app.repository.view import ViewRepository
from itests.test_evaluation import begin, evaluate, rows
from itests.test_event_api import (  # noqa: F401  (fixtures)
    build_client,
    post,
    start_event,
)
from itests.test_tasks import RELEASED, make_task


class Forgetful:
    """The catalogue, but it does not return the fields or the steps it is told to forget."""

    def __init__(self, real: Any, *, fields: bool = False, steps: bool = False) -> None:
        self._real, self._fields, self._steps = real, fields, steps
        self.asked: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def data_fields_by_uid(self, uids: Any) -> dict[uuid.UUID, Any]:
        self.asked.append("data_fields_by_uid")
        return {} if self._fields else await self._real.data_fields_by_uid(uids)

    async def steps(self, uids: Any) -> dict[uuid.UUID, StepInfo]:
        self.asked.append("steps")
        return {} if self._steps else await self._real.steps(uids)


async def with_catalog(catalog: Any, action: Any) -> Any:
    real = current_catalog()
    use_catalog(catalog(real))
    try:
        return await action()
    finally:
        use_catalog(real)


async def test_a_value_whose_field_the_configurator_does_not_know_stops_the_evaluation(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-unknown-1")
    assert await rows(
        db, f"SELECT 1 FROM runtime.onboarding_case_value WHERE onboarding_case_uid = '{case}'"
    ), "the start event recorded values"

    async def state() -> Any:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
            return await ViewRepository(session).state(uuid.UUID(case))

    with pytest.raises(ConfigUnavailable) as caught:
        await with_catalog(lambda real: Forgetful(real, fields=True), state)
    assert caught.value.status_code == 503 and caught.value.code == "config_unavailable"
    assert (await state()).state.values, "with the field known, the same state loads"


async def test_a_step_that_ran_but_is_not_known_stops_the_evaluation(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-unknown-2")
    await evaluate(db, case)  # S01 starts: a step instance exists

    async def state() -> Any:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
            return await ViewRepository(session).state(uuid.UUID(case))

    with pytest.raises(ConfigUnavailable):
        await with_catalog(lambda real: Forgetful(real, steps=True), state)
    assert "S01" in (await state()).state.step_instances


async def test_a_screen_still_shows_what_it_can_when_a_step_is_not_known(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-unknown-3")
    await evaluate(db, case)

    async def listing() -> Any:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
            return await ViewRepository(session).step_instances(uuid.UUID(case))

    assert await with_catalog(lambda real: Forgetful(real, steps=True), listing) == []
    assert await listing(), "and shows the steps when they are known"


async def test_a_version_with_no_snapshot_is_an_error_not_an_empty_definition(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-unknown-4")

    class NoSnapshot(Forgetful):
        async def snapshot(self, version_uid: uuid.UUID) -> None:
            return None

    async def definition() -> Any:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
            return await ViewRepository(session).snapshot_json(uuid.UUID(case))

    with pytest.raises(ConfigUnavailable):
        await with_catalog(lambda real: NoSnapshot(real), definition)
    assert await definition(), "the published definition is there"


# ---------------------------------------------------------------- no HTTP call under a row lock
async def test_the_names_a_task_needs_are_asked_for_before_its_row_is_locked(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-lock-1")
    task = await make_task(db, case, event_type=RELEASED)
    order: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if "FOR UPDATE" in statement:
            order.append("LOCK")

    class Marks(Forgetful):
        async def steps(self, uids: Any) -> dict[uuid.UUID, StepInfo]:
            order.append("STEPS")
            return await super().steps(uids)

    event.listen(db.sync_connection, "before_cursor_execute", record)
    try:

        async def locked() -> Any:
            async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
                return await TaskRepository(session).get(uuid.UUID(task), lock=True)

        got = await with_catalog(lambda real: Marks(real), locked)
    finally:
        event.remove(db.sync_connection, "before_cursor_execute", record)
    assert got is not None and got.uid == uuid.UUID(task)
    assert order and order[-1] == "LOCK", order
    assert "STEPS" not in order[order.index("LOCK") :], "no call to the configurator under the lock"
