"""Phase 4: a send retried by Temporal on the case's own rule, and given up at its limit.

The simulated HIBCC lookup fails for a name that holds ``[outage]``. The case's configuration says
two tries, one second apart: the row must be dead-lettered after the second, the controller told
(``executor.call.failed``), and the workflow must keep going.
"""

# ruff: noqa: F811
from __future__ import annotations

from sqlalchemy import text

from app.temporal.client import wake_case
from app.temporal.worker import build_worker
from itests.test_temporal_gate1 import Rig, rig, until  # noqa: F401


async def _set(r: Rig, key: str, value: str) -> None:
    async with r.engine.begin() as conn:
        await conn.execute(
            text("UPDATE config.config_parameter SET value_text = :v WHERE param_key = :k"),
            {"k": key, "v": value},
        )


async def test_a_failing_send_is_retried_on_the_case_rule_then_dead_lettered(rig: Rig) -> None:
    await _set(rig, "outbox_max_attempts", "2")
    await _set(rig, "outbox_retry_base_seconds", "1")
    case = await rig.start_case("act-a", legal_name="Acme [outage]")
    async with build_worker(rig.env.client, rig.settings, rig.activities().all()):
        handle = await wake_case(rig.env.client, rig.settings, case)

        async def dead() -> bool:
            return bool(
                await rig.scalar(
                    "SELECT count(*) FROM runtime.outbox_action "
                    f"WHERE onboarding_case_uid = '{case}' AND status = 'dead_letter'"
                )
            )

        await until(dead, "the failing send to be dead-lettered")
        retries = await rig.scalar(
            "SELECT retry_count FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND status = 'dead_letter' LIMIT 1"
        )

        async def told() -> bool:
            return bool(
                await rig.scalar(
                    "SELECT count(*) FROM runtime.event_inbox "
                    f"WHERE onboarding_case_uid = '{case}' AND event_type = 'executor.call.failed' "
                    "AND status <> 'new'"
                )
            )

        await until(told, "the controller to have seen executor.call.failed")
        assert (await handle.describe()).status.name == "RUNNING"  # the case goes on
    assert retries == 2
