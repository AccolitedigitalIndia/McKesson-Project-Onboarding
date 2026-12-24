"""The settings of the checks that belong to no case: a missing or bad one gives its default."""

from __future__ import annotations

import pytest

from app.config_client import ConfigUnavailable
from app.repository import parameters


class Catalog:
    def __init__(self, values: dict[str, str | None], *, down: bool = False) -> None:
        self.values, self.down = values, down

    async def parameter(self, key: str, version_uid: object) -> str | None:
        assert version_uid is None  # a foundation setting names no workflow version
        if self.down:
            raise ConfigUnavailable("down")
        return self.values.get(key)


def use(monkeypatch: pytest.MonkeyPatch, catalog: Catalog) -> None:
    monkeypatch.setattr(parameters, "current_catalog", lambda: catalog)


async def test_a_number_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, Catalog({"pending_event_max_age_seconds": "7200"}))
    assert await parameters.foundation_number("pending_event_max_age_seconds", 86400.0) == 7200.0


@pytest.mark.parametrize("value", [None, "", "abc", "0", "-5"])
async def test_a_missing_or_bad_number_gives_the_default(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    use(monkeypatch, Catalog({"k": value}))
    assert await parameters.foundation_number("k", 86400.0) == 86400.0


async def test_the_default_is_used_when_the_configurator_service_is_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, Catalog({}, down=True))
    assert await parameters.foundation_number("k", 3600.0) == 3600.0
    assert await parameters.foundation_choice("k", ("log", "task"), "log") == "log"
    assert await parameters.foundation_text("k", "onboarding.team_lead") == "onboarding.team_lead"


async def test_a_choice_must_be_one_of_the_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, Catalog({"a": " task ", "b": "email"}))
    assert await parameters.foundation_choice("a", ("log", "task"), "log") == "task"
    assert await parameters.foundation_choice("b", ("log", "task"), "log") == "log"


async def test_a_text_is_trimmed_and_empty_gives_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(monkeypatch, Catalog({"a": " credit.team_lead ", "b": "   "}))
    assert await parameters.foundation_text("a", "x") == "credit.team_lead"
    assert await parameters.foundation_text("b", "x") == "x"
