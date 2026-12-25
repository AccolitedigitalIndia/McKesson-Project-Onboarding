"""Gate 1 of the Temporal spike: Step 1 (ON SVOC) of the v2 workflow, driven by Temporal.

Real PostgreSQL (committed rows, the v2 workflow published), the real activities
(``evaluate_and_apply``, ``execute_action``) on the real controller and executor code, the
simulated adapters, and a local Temporal server. The questions of the gate:

* does a Secure VOC event drive a case through the entities and the three lookups to the Sales
  review task, with nothing but ids in Temporal's history?
* does the case survive its worker being replaced mid-run, with another version of the controller
  code, and without an action being sent twice?
* does the history stay small?

It needs ``WORKFLOW_TEST_DATABASE_URL`` (a throwaway database: the workflow schemas are dropped and
recreated) and ``TEMPORAL_CLI_PATH`` (see ``test_temporal_hello.py``).
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from temporalio.client import WorkflowHandle
from temporalio.testing import WorkflowEnvironment

from app.adapters.factory import default_adapters
from app.callers import BFF_INTERNAL, EVENT_SOURCE
from app.config import Settings
from app.executor.factory import default_factory
from app.executor.services import ExecutorServices
from app.main import create_app
from app.rules import default_rules
from app.runtime.claim import PendingEvent
from app.runtime.evaluation import evaluate_onboarding
from app.temporal.client import wake_case
from app.temporal.runner_activities import Activities
from app.temporal.worker import build_worker
from conftest import MIGRATIONS
from itests.helpers import (
    ALL_PERMISSIONS,
    EMAIL,
    EVENT_TOKEN,
    SUPER_SCOPE,
    TEST_ACTOR,
    TEST_ACTOR_EXTRA,
    TEST_TOKEN,
    live_clients,
    start_event,
)
from itests.test_temporal_hello import _environment
from testing.sql_files import SCRIPTS_DIR, scripts, statements

SALES_REVIEW = "Sales review of what was found"


def _alembic(url: str, *args: str) -> None:
    import os

    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), *args],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url},
    )


class Rig:
    """The committed v2 database, the event door and the staff routes, and a Temporal server."""

    def __init__(self, url: str, env: WorkflowEnvironment) -> None:
        self.url = url
        self.env = env
        self.engine = create_async_engine(normalize_url(url))
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.settings = Settings(
            database_url=url,
            temporal_task_queue=f"gate1-{uuid.uuid4()}",
            service_tokens={BFF_INTERNAL: TEST_TOKEN, EVENT_SOURCE: EVENT_TOKEN},
        )
        app = create_app(self.settings)
        app.state.session_factory = self.sessions

        async def held(_s: AsyncSession, user_uid: uuid.UUID) -> frozenset[str]:
            held_now = ALL_PERMISSIONS | TEST_ACTOR_EXTRA
            return held_now if str(user_uid) == TEST_ACTOR else frozenset()

        app.state.permission_loader = held
        transport = httpx.ASGITransport(app=app)
        self.door = httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"X-Service-Token": EVENT_TOKEN}
        )
        self.staff = httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={
                "X-Service-Token": TEST_TOKEN,
                "X-Tenant-Scope": SUPER_SCOPE,
                "X-Actor-Uid": TEST_ACTOR,
            },
        )

    def activities(self, handler_name: str = "a") -> Activities:
        rules = default_rules(self.settings.rules_mode)

        async def handler(
            session: AsyncSession, case: uuid.UUID, events: list[PendingEvent]
        ) -> None:
            # the two "versions" of the controller code the gate swaps between workers
            await evaluate_onboarding(session, case, events, rules)

        handler.__name__ = f"controller_{handler_name}"
        services = ExecutorServices(adapters=default_adapters("simulated", live_clients()))
        return Activities(
            self.sessions, handler, default_factory(), services, send_timeout_seconds=15
        )

    async def start_case(self, opportunity: str, legal_name: str = "Patel Ophthalmology") -> str:
        body = start_event(opportunity, identifiers={"npi": "1234567893"})
        body["values"] = {
            **body["values"],
            "legal_name": legal_name,
            "address": {"city": "Austin", "state": "TX"},
        }
        response = await self.door.post("/events", json=body)
        assert response.status_code == 202, response.text
        return str(response.json()["onboarding_case_uid"])

    async def scalar(self, sql: str) -> Any:
        async with self.engine.connect() as conn:
            return (await conn.exec_driver_sql(sql)).scalar_one_or_none()

    async def write(self, sql: str) -> Any:
        """Run a statement that changes data, committed."""
        async with self.engine.begin() as conn:
            result = await conn.exec_driver_sql(sql)
            return result.scalar_one_or_none() if result.returns_rows else None

    async def open_task(self, case: str, title_start: str) -> str | None:
        found = await self.scalar(
            "SELECT uid FROM runtime.task WHERE onboarding_case_uid = "
            f"'{case}' AND title LIKE '{title_start}%' AND status IN ('open', 'in_progress') "
            "LIMIT 1"
        )
        return str(found) if found else None

    async def steps(self, case: str) -> dict[str, str]:
        async with self.engine.connect() as conn:
            found = (
                await conn.exec_driver_sql(
                    "SELECT s.code, i.status FROM runtime.workflow_step_instance i "
                    "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
                    f"WHERE i.onboarding_case_uid = '{case}'"
                )
            ).all()
        return {str(c): str(s) for c, s in found}

    async def release(self, case: str) -> None:
        task = await self.open_task(case, SALES_REVIEW)
        assert task is not None
        response = await self.staff.post(
            f"/tasks/{task}/approve", json={"actor": "a.shah", "answer": "release"}
        )
        assert response.status_code == 200, response.text

    async def history_length(self, handle: WorkflowHandle[Any, Any]) -> int:
        return len((await handle.fetch_history()).events)

    async def close(self) -> None:
        await self.door.aclose()
        await self.staff.aclose()
        await self.engine.dispose()


async def until(condition: Callable[[], Awaitable[bool]], what: str, seconds: float = 90.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not await condition():
        assert asyncio.get_running_loop().time() < deadline, f"timed out waiting for: {what}"
        await asyncio.sleep(0.25)


async def _seed_v2(
    url: str, before_publish: Callable[[AsyncConnection], Awaitable[None]] | None
) -> None:
    """The v2 workflow, seeded and published, committed. ``before_publish`` may still change the
    draft (a published version cannot change)."""
    engine = create_async_engine(normalize_url(url))
    async with engine.begin() as conn:
        for path in [*scripts(), *sorted((SCRIPTS_DIR / "v2").glob("*.sql"))]:
            if path.name.startswith("190") and before_publish is not None:
                await before_publish(conn)
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
    await engine.dispose()


async def _teardown(url: str) -> None:
    # empty every table first: the downgrade refuses to run over rows made after its migration
    engine = create_async_engine(normalize_url(url))
    async with engine.begin() as conn:
        tables = (
            await conn.exec_driver_sql(
                "SELECT format('%I.%I', schemaname, tablename) FROM pg_tables "
                "WHERE schemaname IN ('runtime', 'config')"
            )
        ).all()
        if tables:
            await conn.exec_driver_sql(
                "TRUNCATE " + ", ".join(str(t[0]) for t in tables) + " CASCADE"
            )
        # what the cases created in the onboard schema (the contact and the tenants): other
        # tests make the same ones inside a transaction, and would find the code taken
        await conn.exec_driver_sql(f"DELETE FROM onboard.\"user\" WHERE email = '{EMAIL}'")
        await conn.exec_driver_sql(
            "DELETE FROM onboard.user_group WHERE tenant_uid IN "
            "(SELECT uid FROM onboard.tenant WHERE tenant_code LIKE 'OPP\\_%')"
        )
        await conn.exec_driver_sql(
            "DELETE FROM onboard.user_tenant WHERE tenant_uid IN "
            "(SELECT uid FROM onboard.tenant WHERE tenant_code LIKE 'OPP\\_%')"
        )
        await conn.exec_driver_sql("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'OPP\\_%'")
    await engine.dispose()
    _alembic(url, "downgrade", "MTIS_0001")
    _alembic(url, "upgrade", "head")


@contextlib.asynccontextmanager
async def running_rig(
    url: str, before_publish: Callable[[AsyncConnection], Awaitable[None]] | None = None
) -> AsyncIterator[Rig]:
    """A rig on a seeded database, taken off again afterwards (committed rows would block the next
    run's downgrade). ``before_publish`` changes the draft before it is published."""
    await _seed_v2(url, before_publish)
    try:
        async with await _environment() as env:
            r = Rig(url, env)
            try:
                yield r
            finally:
                await r.close()
    finally:
        await _teardown(url)


@pytest_asyncio.fixture
async def rig(fresh_workflow_schema: str) -> AsyncIterator[Rig]:
    """Empty workflow schemas with the v2 workflow seeded and published, committed."""
    async with running_rig(fresh_workflow_schema) as r:
        yield r


async def _review_is_open(r: Rig, case: str) -> bool:
    return await r.open_task(case, SALES_REVIEW) is not None


async def test_secure_voc_runs_to_the_sales_review_and_the_release_on_temporal(rig: Rig) -> None:
    acts = rig.activities()
    case = await rig.start_case("gate1-a")
    async with build_worker(rig.env.client, rig.settings, acts.all()):
        handle = await wake_case(rig.env.client, rig.settings, case)
        await until(lambda: _review_is_open(rig, case), "the Sales review task")
        assert (await rig.steps(case)) == {"S01": "started"}
        review_history = await rig.history_length(handle)
        # Sales releases the case: the event is stored, then the workflow is woken
        await rig.release(case)
        await wake_case(rig.env.client, rig.settings, case)

        async def step_one_done() -> bool:
            return (await rig.steps(case)).get("S01") in ("done", "complete", "completed")

        await until(step_one_done, "Step 1 done")
        steps = await rig.steps(case)
        total_history = await rig.history_length(handle)
    print(
        f"GATE1 history events: at the review {review_history}, after the release {total_history}"
    )
    assert "S02" in steps  # Step 2 (the invitation) began at the release
    assert review_history < 200  # one workflow, a few dozen events: ids only


async def test_the_case_survives_its_worker_being_replaced_mid_run(rig: Rig) -> None:
    case = await rig.start_case("gate1-b")
    first, second = rig.activities("a"), rig.activities("b")
    handle = None
    async with build_worker(rig.env.client, rig.settings, first.all()):
        handle = await wake_case(rig.env.client, rig.settings, case)

        async def first_evaluation_done() -> bool:
            return bool(
                await rig.scalar(
                    "SELECT count(*) FROM runtime.outbox_action "
                    f"WHERE onboarding_case_uid = '{case}'"
                )
            )

        await until(first_evaluation_done, "the first evaluation")
    # the first worker is gone, in the middle of the run. Another one, with another version of the
    # controller code, takes over: nothing in the history depends on the old code
    async with build_worker(rig.env.client, rig.settings, second.all()):
        await wake_case(rig.env.client, rig.settings, case)
        await until(lambda: _review_is_open(rig, case), "the Sales review task after the swap")
        history = await rig.history_length(handle)
    # no action was sent twice: one row per action, each done once
    duplicated = await rig.scalar(
        "SELECT count(*) FROM (SELECT payload->>'operation' op, count(*) c "
        "FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND action_type = 'call_adapter' "
        "GROUP BY 1 HAVING count(*) > 1) d"
    )
    unfinished = await rig.scalar(
        "SELECT count(*) FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND status NOT IN ('done', 'dead_letter')"
    )
    print(f"GATE1 swap: history events {history}")
    assert duplicated == 0
    assert unfinished == 0
    assert history < 200
