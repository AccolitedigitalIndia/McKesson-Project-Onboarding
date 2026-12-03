"""The step descriptions the Configurator shows: complete, current, honest about mocks."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.mocks import mock_reason
from tests.integration.test_seed_scripts import rows, seeded  # noqa: F401  (fixture)

PARTS = ("Starts when:", "Done when:", "Material inputs:", "If an input changes:")
MARKERS = ("simulated", "stand in", "stands in", "mock")


async def descriptions(engine: AsyncEngine, workflow: str) -> dict[str, str]:
    found = await rows(
        engine,
        "SELECT s.code, s.description FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = '"
        + workflow
        + "'",
    )
    return {code: text for code, text in found}


@pytest.mark.parametrize("workflow", ["provider_solutions", "provider_site"])
async def test_every_step_has_a_complete_description(
    seeded: AsyncEngine,  # noqa: F811
    workflow: str,
) -> None:
    for code, text in (await descriptions(seeded, workflow)).items():
        missing = [p for p in PARTS if p not in text]
        assert not missing, f"{workflow} {code} lacks {missing}"
        assert (
            text.index(PARTS[0])
            < text.index(PARTS[1])
            < text.index(PARTS[2])
            < text.index(PARTS[3])
        )


async def test_the_descriptions_say_what_this_build_does(seeded: AsyncEngine) -> None:  # noqa: F811
    d = await descriptions(seeded, "provider_solutions")
    assert "need correcting" in d["S01"] and "NPI" in d["S01"], "the check and its task"
    assert "S01 is done" in d["S02"], "S02 starts when S01's records are created and checked"
    assert "invitation" not in d["S03"], "the invitation is S21's, not the launch's"
    assert "approved (S21)" in d["S05"]
    assert "okta.invitation.sent" in d["S21"] and "AND the invitation" in d["S21"]
    assert "shell account" in d["S04"] and "shell account" not in d["S16"]


async def test_a_step_with_a_simulated_adapter_or_a_stand_in_task_says_so(
    seeded: AsyncEngine,  # noqa: F811
) -> None:
    d = await descriptions(seeded, "provider_solutions")
    found = await rows(
        seeded,
        "SELECT s.code, a.action_type, o.operation_key, ad.adapter_key, a.params "
        "FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid "
        "AND w.workflow_key = 'provider_solutions' "
        "LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid "
        "LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid "
        "WHERE a.action_type IN ('call_adapter', 'create_task')",
    )
    silent: set[str] = set()
    for code, kind, operation, adapter, params in found:
        what: Any = f"{adapter}.{operation}" if kind == "call_adapter" else None
        if kind == "create_task":
            what = (json.loads(params) if isinstance(params, str) else params).get("title")
        if mock_reason(kind, what) and not any(m in d[code].lower() for m in MARKERS):
            silent.add(code)
    assert silent == set(), f"steps with a mock that their description does not mention: {silent}"


async def test_the_child_has_its_own_s01_and_s02_text(seeded: AsyncEngine) -> None:  # noqa: F811
    d = await descriptions(seeded, "provider_site")
    assert "child" in d["S01"] and "no entity actions" in d["S01"]
    assert "child" in d["S02"] and "S01" in d["S02"]
