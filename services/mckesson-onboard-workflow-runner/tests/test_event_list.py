"""The list of known events (config.event_definition) and its checks (MPL-1183, AC2/AC5).

No database: the list is read from the release SQL that seeds it, and the code is read for the event
types it names. An event type the code raises or waits for must be on the list, or it is refused.
"""

from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

from app.config_client import ConfigUnavailable
from app.errors import ApiError
from app.executor import outbox
from app.runtime.intake import accept_event
from app.schemas import EventIn

REPO_ROOT = Path(__file__).resolve().parents[3]
RELEASES = REPO_ROOT / "packages" / "python" / "mckesson-onboard-db" / "migrations" / "releases"
RUNNER_SRC = Path(__file__).resolve().parents[1] / "src"

# One INSERT into the list, up to its ON CONFLICT clause; a row of it starts ('<uuid>', '<uuid>',
# '<event type>', ...: created_by, updated_by, event_type.
_INSERT = re.compile(r"INSERT INTO config\.event_definition.*?ON CONFLICT[^;]*;", re.DOTALL)
_DEFINITION_ROW = re.compile(
    r"\(\s*'[0-9a-f-]{36}',\s*'[0-9a-f-]{36}',\s*'([a-z0-9_]+(?:\.[a-z0-9_]+)+)'"
)

# Event types the code names that have no definition yet. Each needs a reason; the second test fails
# when one is added to the list, so this cannot go stale.
KNOWN_UNLISTED = {
    # Only the augmentation operation raises it, and only the removed provider_solutions workflow
    # used that. Add its definition with a new Alembic revision before a workflow uses it.
    "onboard.augmentation.scored": "no current workflow uses the augmentation operation",
}


def listed_event_types() -> set[str]:
    """Every event type a release seeds into config.event_definition."""
    found: set[str] = set()
    for sql in RELEASES.rglob("*.sql"):
        for statement in _INSERT.findall(sql.read_text(encoding="utf-8")):
            found.update(_DEFINITION_ROW.findall(statement))
    return found


def named_event_types() -> dict[str, str]:
    """Event types the runner's code names: a ``response_event``, or a ``*_EVENT`` or
    ``*_EVENT_TYPE`` constant. Returns each with where it is named."""
    named: dict[str, str] = {}
    for path in RUNNER_SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)):
                continue
            if not isinstance(node.value.value, str):
                continue
            for target in node.targets:
                name = target.id if isinstance(target, ast.Name) else ""
                if name == "response_event" or name.endswith(("_EVENT", "_EVENT_TYPE")):
                    named[node.value.value] = f"{path.name}:{name}"
    return named


# --- the list itself ---


def test_the_list_is_read_from_the_seeds() -> None:
    assert len(listed_event_types()) > 50  # a broken pattern would find nothing


def test_every_event_type_the_code_names_is_on_the_list() -> None:
    missing = {
        event: where
        for event, where in named_event_types().items()
        if event not in listed_event_types() and event not in KNOWN_UNLISTED
    }
    assert not missing, f"not on config.event_definition (add a definition): {missing}"


def test_an_entry_of_the_known_gaps_is_still_a_gap() -> None:
    listed = listed_event_types()
    assert not [e for e in KNOWN_UNLISTED if e in listed], (
        "now on the list: remove it from the gaps"
    )
    assert set(KNOWN_UNLISTED) <= set(named_event_types()), "no longer in the code: remove it"


def test_the_event_kinds_of_ac5_are_on_the_list() -> None:
    listed = listed_event_types()
    assert {e for e in listed if re.fullmatch(r"milestone\.[a-z0-9_]+\.reached", e)}
    assert {e for e in listed if e.startswith("workflow.timer.") and e.endswith(".due")}
    assert "onboard.account.created" in listed  # an onboarding account was created
    assert "salesforce.opportunity.secure_voc" in listed  # the event that starts an onboarding


# --- an event that is not on the list is caught ---


class _NoDefinitions:
    async def definition(self, event_type: str) -> None:
        return None


def _event(event_type: str) -> EventIn:
    return EventIn.model_validate(
        {
            "event_type": event_type,
            "dedupe_key": "k1",
            "subject": {"onboarding_id": str(uuid.uuid4())},
        }
    )


async def test_the_door_refuses_an_unlisted_event_and_logs_it() -> None:
    with capture_logs() as logs, pytest.raises(ApiError) as refused:
        await accept_event(  # type: ignore[arg-type]
            _NoDefinitions(),
            _event("made_up.thing.happened"),
            SimpleNamespace(),
            caller_kind="system",
        )
    assert (refused.value.status_code, refused.value.code) == (422, "unknown_event_type")
    [line] = [e for e in logs if e["event"] == "event_rejected"]
    assert line["log_level"] == "warning"
    assert (line["category"], line["outcome"]) == ("domain_event", "rejected")
    assert line["reason"] == "unknown_event_type" and line["event_type"] == "made_up.thing.happened"


class _Session:
    """A session that counts the statements run: an event written to the inbox is one."""

    def __init__(self) -> None:
        self.statements = 0

    async def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        self.statements += 1
        return SimpleNamespace(scalar_one_or_none=lambda: None)


def _catalog(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    """The catalog answers with ``answer``; if that is an exception, it is unreachable."""

    async def event_definition(_event_type: str) -> Any:
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        outbox, "current_catalog", lambda: SimpleNamespace(event_definition=event_definition)
    )


def _item() -> Any:
    return SimpleNamespace(
        uid=uuid.uuid4(),
        onboarding_case_uid=uuid.uuid4(),
        tenant_uid=uuid.uuid4(),
        action_type="call_adapter",
    )


async def test_an_executor_event_that_is_not_on_the_list_is_refused_not_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _catalog(monkeypatch, None)  # the catalog answered: there is no such event
    session = _Session()
    with capture_logs() as logs:
        await outbox._raise_event(session, _item(), "made_up.thing.happened", "dk", "text", {})  # type: ignore[arg-type]
    assert session.statements == 0  # nothing was written to the inbox
    [line] = [e for e in logs if e["event"] == "event_rejected"]
    assert line["log_level"] == "error"
    assert (line["category"], line["outcome"]) == ("domain_event", "rejected")


async def test_an_executor_event_is_still_raised_when_the_catalog_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An outage is not "not on the list": the controller finds the event by its type."""
    _catalog(monkeypatch, ConfigUnavailable("down"))
    session = _Session()
    with capture_logs() as logs:
        await outbox._raise_event(session, _item(), "executor.call.failed", "dk", "text", {})  # type: ignore[arg-type]
    assert session.statements == 1  # the event was written to the inbox, with no definition
    assert [e["event"] for e in logs] == ["event_definition_unavailable"]
