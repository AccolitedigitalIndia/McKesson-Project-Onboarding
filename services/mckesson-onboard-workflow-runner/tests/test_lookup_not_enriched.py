"""AC12: a lookup that does not answer ends as "not enriched", and a lookup that disagrees with what
Sales entered says which fields differ."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

import pytest

from app.adapters.base import AdapterContext, AdapterResult
from app.adapters.factory import AdapterFactory, default_adapters
from app.adapters.lookups import HibccLookup, LexisNexisLookup, NpiLookup
from app.clients import ServiceClients
from app.config import get_settings
from tests.test_intake_limits import REQUIRED

CTX = AdapterContext(uuid.uuid4(), "OPP_PATEL_1", uuid.uuid4())
ADDRESS = {"street": "1 Main St", "city": "Austin", "state": "TX", "zip": "78701"}


class Answering:
    """A client that answers with a fixed body."""

    def __init__(self, body: dict[str, Any] | None) -> None:
        self.body = body

    async def lookup(
        self, system: str, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any] | None:
        return self.body


def lexis(body: dict[str, Any] | None, *, legal_name: str = "Patel Ophthalmology") -> Any:
    factory = AdapterFactory()
    factory.register(LexisNexisLookup, Answering(body))
    return factory.create("lexisnexis.lookup", {"legal_name": legal_name, "address": ADDRESS})


def test_every_lookup_is_timed_and_the_other_operations_are_not() -> None:
    assert LexisNexisLookup.timed and HibccLookup.timed and NpiLookup.timed
    factory = default_adapters("simulated", ServiceClients.unconnected())
    request = factory.create("hibcc.request_hin", {"legal_name": "x", "address": {}})
    assert request.timed is False, "a HIN request is not idempotent: it is never retried here"


def test_a_lookup_that_never_answered_is_marked_not_enriched() -> None:
    result = lexis({}).not_enriched()
    assert result == AdapterResult("ignored", {"not_enriched": True})


async def test_an_answer_that_matches_what_sales_entered_has_no_mismatch() -> None:
    answer = {"legal_name": "  patel   OPHTHALMOLOGY ", "address": {**ADDRESS, "city": "AUSTIN"}}
    result = await lexis(answer).call(CTX)
    assert result.outcome == "found" and "mismatch" not in result.data


async def test_an_answer_that_differs_names_the_fields_and_never_their_values() -> None:
    answer = {"legal_name": "Other Clinic LLC", "address": {**ADDRESS, "city": "Dallas"}}
    result = await lexis(answer).call(CTX)
    assert result.data["mismatch"] == ["legal_name", "address"]
    assert "Other" not in str(result.data["mismatch"]) and "Dallas" not in str(
        result.data["mismatch"]
    )


async def test_a_system_that_does_not_return_a_name_or_address_is_not_compared() -> None:
    result = await lexis({"reference": "abc"}).call(CTX)
    assert result.outcome == "found" and "mismatch" not in result.data


async def test_a_customer_the_system_does_not_know_has_nothing_to_compare() -> None:
    result = await lexis(None).call(CTX)
    assert result == AdapterResult("not_found", {"found": False})


# ------------------------------------------------------------------------------ the settings
@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    for name in ("LOOKUP_TIMEOUT_SECONDS", "EXECUTOR_SEND_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_a_lookup_has_60_seconds_and_the_send_timeout_leaves_room_for_two_tries(
    env: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    assert settings.lookup_timeout_seconds == 60
    assert settings.executor_send_timeout_seconds > 2 * settings.lookup_timeout_seconds
    assert settings.executor_claim_timeout_seconds >= 2 * settings.executor_send_timeout_seconds


def test_the_lookup_timeout_can_be_changed(env: pytest.MonkeyPatch) -> None:
    env.setenv("LOOKUP_TIMEOUT_SECONDS", "20")
    assert get_settings().lookup_timeout_seconds == 20


def test_a_send_timeout_that_would_cut_off_the_second_try_is_refused(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("LOOKUP_TIMEOUT_SECONDS", "60")
    env.setenv("EXECUTOR_SEND_TIMEOUT_SECONDS", "120")
    env.setenv("EXECUTOR_CLAIM_TIMEOUT_SECONDS", "300")
    with pytest.raises(RuntimeError, match="EXECUTOR_SEND_TIMEOUT_SECONDS"):
        get_settings()
