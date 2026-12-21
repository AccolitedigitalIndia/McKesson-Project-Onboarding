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

from app.config_client import ConfigUnavailable, EventDefinition
from app.errors import ApiError
from app.executor import outbox
from app.runtime.intake import accept_event
from app.schemas import EventIn

REPO_ROOT = Path(__file__).resolve().parents[3]
RELEASES = REPO_ROOT / "packages" / "python" / "mckesson-onboard-db" / "migrations" / "releases"
RUNNER_SRC = Path(__file__).resolve().parents[1] / "src"

# One INSERT into the list, up to its ON CONFLICT clause; a row of it starts ('<uuid>', '<uuid>',
# '<event type>', ...: created_by, updated_by, event_type.
_INSERT_START = re.compile(r"INSERT INTO config\.event_definition\b")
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
        for statement in _insert_statements(sql.read_text(encoding="utf-8")):
            found.update(_DEFINITION_ROW.findall(statement))
    return found


def _insert_statements(text: str) -> list[str]:
    """Each ``INSERT INTO config.event_definition`` statement, up to the ``;`` that ends it (a
    ``;`` inside a quoted string, ``''`` being an escaped quote, does not end it)."""
    statements: list[str] = []
    for start in _INSERT_START.finditer(text):
        in_quote = False
        for i in range(start.start(), len(text)):
            char = text[i]
            if char == "'":
                in_quote = not in_quote  # '' flips twice: an escaped quote stays inside
            elif char == ";" and not in_quote:
                statements.append(text[start.start() : i])
                break
        else:
            statements.append(text[start.start() :])
    return statements


def named_event_types() -> dict[str, str]:
    """Event types the runner's code names: a ``response_event``, or a ``*_EVENT`` or
    ``*_EVENT_TYPE`` constant. Returns each with where it is named."""
    named: dict[str, str] = {}
    for path in RUNNER_SRC.rglob("*.py"):
        named.update(_named_in(path.read_text(encoding="utf-8"), path.name))
    return named


def _named_in(source: str, where: str) -> dict[str, str]:
    """The event types one module names: ``X_EVENT = "..."``, ``X_EVENT: str = "..."`` and
    ``X_EVENT: Final = "..."`` alike."""
    named: dict[str, str] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        value = node.value
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            continue
        for target in targets:
            name = target.id if isinstance(target, ast.Name) else ""
            if name == "response_event" or name.endswith(("_EVENT", "_EVENT_TYPE")):
                named[value.value] = f"{where}:{name}"
    return named


# --- the list itself ---


def test_the_list_is_read_from_the_seeds() -> None:
    listed = listed_event_types()
    assert len(listed) > 50  # a broken parser would find nothing
    # and not just fewer: these must be found (a statement swallowed by the one before is caught)
    assert {
        "executor.call.failed",
        "executor.replay.succeeded",
        "onboard.account.created",
        "salesforce.opportunity.secure_voc",
    } <= listed
    assert any(re.fullmatch(r"milestone\.[a-z0-9_]+\.reached", e) for e in listed)
    assert any(re.fullmatch(r"workflow\.timer\.[a-z0-9_]+\.due", e) for e in listed)


def test_the_statement_split_ends_at_its_own_semicolon() -> None:
    sql = (
        "INSERT INTO config.event_definition (a) VALUES\n"
        "('x', 'y', 'one.two', 'it''s; fine');\n"
        "INSERT INTO config.event_definition (a) VALUES\n"
        "('x', 'y', 'three.four', 'no conflict clause');\n"
    )
    first, second = _insert_statements(sql)
    assert "one.two" in first and "three.four" not in first
    assert "three.four" in second


def test_annotated_constants_are_found_as_named_event_types() -> None:
    source = (
        'A_EVENT: str = "a.b.c"\nB_EVENT_TYPE: Final = "d.e.f"\nC_EVENT = "g.h.i"\nOTHER = "x.y"\n'
    )
    assert set(_named_in(source, "m.py")) == {"a.b.c", "d.e.f", "g.h.i"}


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
    """A session that counts the statements run: an event written to the inbox is one. It keeps
    the parameters of each."""

    def __init__(self) -> None:
        self.statements = 0
        self.params: list[dict[str, Any]] = []

    async def execute(self, _statement: Any, params: dict[str, Any] | None = None) -> Any:
        self.statements += 1
        self.params.append(params or {})
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    async def scalar(self, *_args: Any, **_kwargs: Any) -> int:
        return 0  # no earlier dead letter of this row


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
        retry_count=2,
        payload={},
    )


async def test_an_executor_event_that_is_not_on_the_list_is_flagged_but_still_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The door answers 422 to callers; the executor's own event must not be lost, or the
    controller is never told and the case waits."""
    _catalog(monkeypatch, None)  # the catalog answered: there is no such event
    session = _Session()
    item = _item()
    with capture_logs() as logs:
        await outbox._raise_event(session, item, "made_up.thing.happened", "dk", "text", {})  # type: ignore[arg-type]
    assert session.statements == 1  # the inbox row was written
    assert session.params[0]["def"] is None and session.params[0]["src"] == "executor"
    [line] = [e for e in logs if e["event"] == "executor_event_not_listed"]
    assert line["log_level"] == "warning"
    assert line["category"] == "domain_event" and line["outcome"] == "success"
    assert line["event_type"] == "made_up.thing.happened"
    assert line["outbox_action_uid"] == str(item.uid)


async def test_a_dead_letter_tells_the_controller_when_the_catalog_does_not_list_the_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _catalog(monkeypatch, None)
    session = _Session()
    await outbox._tell_the_controller(session, _item(), "ValueError")  # type: ignore[arg-type]
    assert session.statements == 1
    assert session.params[0]["et"] == outbox.FAILED_EVENT_TYPE == "executor.call.failed"
    assert session.params[0]["def"] is None


async def test_a_listed_executor_event_is_written_with_its_definition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    definition = EventDefinition(
        uid=uuid.uuid4(),
        event_type="executor.call.failed",
        source_system="executor",
        statuses=None,
        description=None,
    )
    _catalog(monkeypatch, definition)
    session = _Session()
    with capture_logs() as logs:
        await outbox._raise_event(session, _item(), "executor.call.failed", "dk", "text", {})  # type: ignore[arg-type]
    assert session.params[0]["def"] == definition.uid
    assert session.params[0]["src"] == "executor"
    assert logs == []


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
    assert logs[0]["category"] == "domain_event" and logs[0]["outcome"] == "success"
