"""Okta event processor factory: parsing, lookup, registration, dispatch."""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from app.okta_events import EventResult, OktaEvent, dispatch, factory, get_processor, register
from app.okta_events.processors.password_set import PasswordSetProcessor


@pytest.fixture
def isolated_registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A copy of the registry, so a test can register processors without leaking them."""
    copy = dict(factory._REGISTRY)
    monkeypatch.setattr(factory, "_REGISTRY", copy)
    return copy


def _event(**overrides: Any) -> OktaEvent:
    base: dict[str, Any] = {
        "event_id": "evt-1",
        "event_type": "user.account.update_password",
        "result": "SUCCESS",
        "okta_user_id": "00uTARGET",
        "published": None,
    }
    return OktaEvent(**{**base, **overrides})


def test_from_raw_keeps_ids_and_outcome_only() -> None:
    event = OktaEvent.from_raw(
        {
            "eventType": "user.lifecycle.suspend",
            "uuid": "evt-9",
            "published": "2026-11-25T01:00:00Z",
            "outcome": {"result": "SUCCESS"},
            "actor": {"id": "00uA", "alternateId": "staff@example.com"},
            "target": [
                {"id": "00uAPP", "type": "AppInstance"},
                {"id": "00uT", "type": "User", "alternateId": "person@example.com"},
            ],
        }
    )
    assert event == OktaEvent(
        event_id="evt-9",
        event_type="user.lifecycle.suspend",
        result="SUCCESS",
        okta_user_id="00uT",
        published="2026-11-25T01:00:00Z",
    )


@pytest.mark.parametrize(
    "raw",
    [{}, {"eventType": 5, "uuid": 7, "outcome": "x", "target": "x"}, {"target": [None, {}]}],
)
def test_from_raw_tolerates_malformed_events(raw: dict[str, Any]) -> None:
    event = OktaEvent.from_raw(raw)
    assert event.event_type == ""
    assert event.okta_user_id is None
    assert event.result is None


def test_password_event_type_has_its_processor() -> None:
    assert isinstance(get_processor("user.account.update_password"), PasswordSetProcessor)


def test_unknown_event_type_gets_the_ignoring_default() -> None:
    assert get_processor("something.new") is factory.DEFAULT_PROCESSOR


async def test_default_processor_ignores() -> None:
    assert await dispatch(_event(event_type="something.new")) is EventResult.IGNORED


def test_a_new_processor_registers_for_all_its_event_types(
    isolated_registry: dict[str, Any],
) -> None:
    @register
    class Suspend:
        event_types: ClassVar[tuple[str, ...]] = ("a.suspend", "a.deactivate")

        async def process(self, event: OktaEvent) -> EventResult:
            return EventResult.APPLIED

    assert type(get_processor("a.suspend")) is Suspend
    assert get_processor("a.suspend") is get_processor("a.deactivate")


def test_registering_a_type_twice_raises(isolated_registry: dict[str, Any]) -> None:
    class Again:
        event_types: ClassVar[tuple[str, ...]] = ("user.account.update_password",)

        async def process(self, event: OktaEvent) -> EventResult:
            return EventResult.NOOP

    with pytest.raises(ValueError, match="already has a processor"):
        register(Again)


async def test_dispatch_returns_the_processor_result_and_logs_it(
    isolated_registry: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    @register
    class Applies:
        event_types: ClassVar[tuple[str, ...]] = ("a.applies",)

        async def process(self, event: OktaEvent) -> EventResult:
            return EventResult.APPLIED

    caplog.set_level("INFO")
    assert await dispatch(_event(event_type="a.applies")) is EventResult.APPLIED
    assert "okta_event_processed" in caplog.text
    assert "Applies" in caplog.text
    assert "duration_ms" in caplog.text


async def test_a_processor_error_is_logged_as_failed_and_propagates(
    isolated_registry: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    @register
    class Boom:
        event_types: ClassVar[tuple[str, ...]] = ("a.boom",)

        async def process(self, event: OktaEvent) -> EventResult:
            raise RuntimeError("db down")

    caplog.set_level("INFO")
    with pytest.raises(RuntimeError):
        await dispatch(_event(event_type="a.boom", event_id="evt-boom"))

    failed = [r for r in caplog.records if "okta_event_processed" in r.getMessage()]
    assert len(failed) == 1
    assert failed[0].levelname == "ERROR"
    text = caplog.text
    assert "Traceback" in text
    assert "RuntimeError: db down" in text
    assert "failed" in text
    assert "evt-boom" in text
    assert "Boom" in text
    assert "duration_ms" in text


@pytest.fixture
def activate(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    async def fake(okta_user_id: str) -> bool:
        asked.append(okta_user_id)
        return True

    monkeypatch.setattr("app.data.onboard_users.activate_by_okta_user_id", fake)
    return asked


async def test_password_processor_applies_on_success(activate: list[str]) -> None:
    assert await dispatch(_event()) is EventResult.APPLIED
    assert activate == ["00uTARGET"]


@pytest.mark.parametrize(
    "overrides", [{"result": "FAILURE"}, {"result": None}, {"okta_user_id": None}]
)
async def test_password_processor_is_a_noop_without_success_or_user(
    activate: list[str], overrides: dict[str, Any]
) -> None:
    assert await dispatch(_event(**overrides)) is EventResult.NOOP
    assert activate == []


async def test_password_processor_noop_when_nobody_was_activated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake(okta_user_id: str) -> bool:
        return False

    monkeypatch.setattr("app.data.onboard_users.activate_by_okta_user_id", fake)
    assert await dispatch(_event()) is EventResult.NOOP
