"""The child workflow has its own, plain S01; the parent keeps the full chain (071)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_seed_scripts import rows, seeded  # noqa: F401  (fixture)


def parsed(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


async def test_the_child_s01_has_no_actions_and_the_parent_s01_has_the_eight(
    seeded: AsyncEngine,  # noqa: F811
) -> None:
    actions = await rows(
        seeded,
        "SELECT w.workflow_key, count(*) FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid "
        "WHERE s.code = 'S01' GROUP BY w.workflow_key",
    )
    assert dict(actions) == {"provider_solutions": 8}, "the child's S01 has no actions"


async def test_the_child_s01_is_done_when_its_record_exists(
    seeded: AsyncEngine,  # noqa: F811
) -> None:
    done = await rows(
        seeded,
        "SELECT w.workflow_key, s.done_when FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid WHERE s.code = 'S01'",
    )
    assert {k: parsed(d) for k, d in done} == {
        "provider_solutions": {"fact": "records_validated"},
        "provider_site": {"fact": "onboarding_exists"},
    }


async def test_the_child_s02_starts_when_the_record_exists_the_parents_when_valid(
    seeded: AsyncEngine,  # noqa: F811
) -> None:
    deps = await rows(
        seeded,
        "SELECT w.workflow_key, d.label, d.condition, "
        "(SELECT count(*) FROM config.dependency_fact f WHERE f.dependency_uid = d.uid) "
        "FROM config.dependency d JOIN config.workflow_step s ON s.uid = d.workflow_step_uid "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid WHERE s.code = 'S02'",
    )
    assert {k: (label, parsed(c), n) for k, label, c, n in deps} == {
        "provider_solutions": (
            "The onboarding records are created and valid (S01)",
            {"fact": "records_validated"},
            1,
        ),
        "provider_site": ("The onboarding exists", {"fact": "onboarding_exists"}, 1),
    }
