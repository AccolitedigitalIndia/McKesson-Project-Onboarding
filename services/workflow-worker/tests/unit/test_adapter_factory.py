"""The adapter factory, the lookup operations and the simulated client."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import BaseModel

from app.adapters.base import AdapterContext, AdapterError, AdapterOperation, AdapterResult
from app.adapters.factory import AdapterFactory, default_adapters
from app.adapters.lookups import HibccLookup, HibccRequestHin, LexisNexisLookup, NpiLookup
from app.adapters.onboarding import ENTITY_OPERATIONS
from app.adapters.simulated import SimulatedLookupClient, has_a_hin
from app.executor.base import PermanentFailure

ADDRESS = {"city": "Austin", "state": "TX"}
ODD = AdapterContext(uuid.uuid4(), "OPP_PATEL_83118943", uuid.uuid4())  # ends in 3
EVEN = AdapterContext(uuid.uuid4(), "OPP_PATEL_83118942", uuid.uuid4())  # ends in 2
LETTER = AdapterContext(uuid.uuid4(), "OPP_PATEL_8311894a", uuid.uuid4())  # ends in a letter


class Echo(BaseModel):
    text: str


class EchoOp(AdapterOperation):
    key = "echo.say"
    inputs_model = Echo

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        return AdapterResult("found", {"said": self.client})


class OtherEcho(EchoOp):
    pass


def test_an_operation_is_built_from_its_key_and_checked_inputs_and_gets_its_client() -> None:
    factory = AdapterFactory()
    factory.register(EchoOp, "the-client")
    operation = factory.create("echo.say", {"text": "hi"})
    assert isinstance(operation, EchoOp)
    assert operation.inputs == Echo(text="hi") and operation.client == "the-client"


async def test_the_operation_uses_its_client() -> None:
    factory = AdapterFactory()
    factory.register(EchoOp, "x")
    result = await factory.create("echo.say", {"text": "hi"}).call(ODD)
    assert result == AdapterResult("found", {"said": "x"})


def test_the_factory_knows_its_operations() -> None:
    factory = AdapterFactory()
    assert factory.operations == frozenset()
    factory.register(EchoOp, None)
    assert factory.operations == frozenset({"echo.say"})


def test_an_operation_can_have_only_one_class() -> None:
    factory = AdapterFactory()
    factory.register(EchoOp, None)
    with pytest.raises(ValueError, match="echo.say already has an operation: EchoOp"):
        factory.register(OtherEcho, None)


def test_register_works_as_a_decorator_and_returns_the_class() -> None:
    assert AdapterFactory().register(EchoOp, None) is EchoOp


def test_an_operation_nobody_wrote_is_a_permanent_failure() -> None:
    with pytest.raises(PermanentFailure, match="no adapter operation okta.create_user_and_invite"):
        AdapterFactory().create("okta.create_user_and_invite", {})


def test_inputs_that_do_not_fit_name_the_fields_and_never_the_values() -> None:
    factory = AdapterFactory()
    factory.register(EchoOp, None)
    with pytest.raises(PermanentFailure) as caught:
        factory.create("echo.say", {"text": 5, "secret": "dr.patel@x"})
    assert "text" in str(caught.value) and "dr.patel" not in str(caught.value)
    with pytest.raises(PermanentFailure, match="inputs not valid: text"):
        factory.create("echo.say", {})


def test_the_modes() -> None:
    # the onboarding's own entities (S01) are real in every mode; "off" turns off outside systems
    own = frozenset(op.key for op in ENTITY_OPERATIONS)
    assert default_adapters("off").operations == own
    assert default_adapters("simulated").operations == own | frozenset(
        {
            "lexisnexis.lookup",
            "hibcc.lookup",
            "hibcc.request_hin",
            "npi.lookup",
            "dnb.lookup",
            "augmentation.score",
            "document_ai.validate_document",
            "salesforce.request_account_number",
            "salesforce.complete_account",
            "docusign.send_prefilled_form",
            "docusign.send_declarations",
            "value_sources.check_value",
        }
    )


# ------------------------------------------------------------------------------ the lookups
def adapters() -> AdapterFactory:
    return default_adapters("simulated")


def name_and_address(name: str) -> dict[str, Any]:
    return {"legal_name": name, "address": ADDRESS}


def test_hibcc_has_a_hin_for_a_tenant_code_that_ends_in_an_odd_digit() -> None:
    assert [has_a_hin(f"OPP_X_{d}") for d in "0123456789"] == [
        False,
        True,
        False,
        True,
        False,
        True,
        False,
        True,
        False,
        True,
    ]
    assert not has_a_hin("OPP_X_a") and not has_a_hin("OPP_X_F") and not has_a_hin("")


async def test_hibcc_finds_a_hin_for_an_odd_tenant_and_records_it_as_an_identifier() -> None:
    result = await adapters().create("hibcc.lookup", name_and_address("Patel")).call(ODD)
    assert result.outcome == "found"
    assert result.data["found"] is True and result.data["simulated"] is True
    hin = result.data["hin"]
    assert hin.startswith("SIM") and result.identifiers == {"hin": hin}


@pytest.mark.parametrize("tenant", [EVEN, LETTER])
async def test_hibcc_finds_nothing_for_an_even_tenant_or_one_that_ends_in_a_letter(
    tenant: AdapterContext,
) -> None:
    result = await adapters().create("hibcc.lookup", name_and_address("Patel")).call(tenant)
    assert result == AdapterResult("not_found", {"found": False})
    assert result.identifiers == {}


async def test_the_hibcc_answer_follows_the_tenant_and_not_the_name() -> None:
    odd = await adapters().create("hibcc.lookup", name_and_address("Acme [not-found]")).call(ODD)
    assert odd.outcome == "found", "the [not-found] marker is for the other systems"
    even = await adapters().create("hibcc.lookup", name_and_address("Patel")).call(EVEN)
    assert even.outcome == "not_found"


async def test_the_other_lookups_have_no_identifiers_and_keep_the_name_markers() -> None:
    lexis = await adapters().create("lexisnexis.lookup", name_and_address("Patel")).call(EVEN)
    assert lexis.outcome == "found" and lexis.identifiers == {} and "hin" not in lexis.data
    gone = (
        await adapters().create("lexisnexis.lookup", name_and_address("Acme [not-found]")).call(ODD)
    )
    assert gone == AdapterResult("not_found", {"found": False})
    npi = await adapters().create("npi.lookup", {"npi": "0000000000"}).call(ODD)
    assert npi.outcome == "not_found"


async def test_a_system_that_cannot_answer_raises_so_the_executor_retries() -> None:
    for system, query in [
        ("hibcc.lookup", name_and_address("Acme [outage]")),
        ("lexisnexis.lookup", name_and_address("Acme [outage]")),
        ("npi.lookup", {"npi": "9999999999"}),
    ]:
        with pytest.raises(AdapterError):
            await adapters().create(system, query).call(ODD)


async def test_the_simulation_is_repeatable_and_copies_nothing_from_the_query() -> None:
    client = SimulatedLookupClient()
    query = name_and_address("Patel Ophthalmology")
    first = await client.lookup("hibcc", query, tenant_code="OPP_X_1")
    assert first == await client.lookup("hibcc", query, tenant_code="OPP_X_1")
    assert first != await client.lookup("hibcc", query, tenant_code="OPP_X_3")
    assert "Patel" not in str(first) and "Austin" not in str(first)


def test_each_lookup_says_where_its_answer_goes() -> None:
    for operation, field in [
        (LexisNexisLookup, "lexisnexis_result"),
        (HibccLookup, "hibcc_result"),
        (NpiLookup, "npi_result"),
    ]:
        assert operation.result_field == field
        assert operation.response_event == "adapters.lookup.responded"


def test_the_lookup_inputs_are_the_ones_the_snapshot_maps() -> None:
    with pytest.raises(PermanentFailure, match="npi"):
        adapters().create("npi.lookup", {})
    with pytest.raises(PermanentFailure, match="address"):
        adapters().create("hibcc.lookup", {"legal_name": "x"})
    with pytest.raises(PermanentFailure, match="zip"):
        adapters().create("npi.lookup", {"npi": "1", "zip": "x"})


# ------------------------------------------------------------------------------ the HIN request
async def test_requesting_a_hin_is_accepted_and_the_hin_comes_later_as_an_event() -> None:
    operation = adapters().create("hibcc.request_hin", name_and_address("Patel"))
    assert isinstance(operation, HibccRequestHin)
    assert operation.response_event is None and operation.result_field is None
    result = await operation.call(EVEN)
    assert result.outcome == "found" and result.identifiers == {}, "no HIN yet"
    assert result.data["status"] == "requested" and result.data["request_id"].startswith("SIMREQ-")
    assert result == await adapters().create("hibcc.request_hin", name_and_address("Patel")).call(
        EVEN
    )


async def test_a_hin_request_to_a_system_that_cannot_answer_is_retried() -> None:
    with pytest.raises(AdapterError):
        await adapters().create("hibcc.request_hin", name_and_address("Acme [outage]")).call(EVEN)


def test_a_hin_request_needs_the_name_and_the_address() -> None:
    with pytest.raises(PermanentFailure, match="address"):
        adapters().create("hibcc.request_hin", {"legal_name": "x"})


# ------------------------------------------------------------------------------ workflow v2
async def test_the_dnb_lookup_is_simulated_and_records_its_own_field() -> None:
    op = adapters().create("dnb.lookup", name_and_address("Patel Ophthalmology"))
    assert op.result_field == "dnb_result" and op.response_event == "adapters.lookup.responded"
    found = await op.call(ODD)
    assert found.outcome == "found" and found.data["found"] and found.data["system"] == "dnb"
    unknown = await adapters().create("dnb.lookup", name_and_address("X [not-found]")).call(ODD)
    assert unknown.outcome == "not_found"


async def test_the_placeholder_score_says_satisfied_and_a_person_can_say_otherwise() -> None:
    op = adapters().create("augmentation.score", {})
    assert op.response_event == "onboard.augmentation.scored"
    assert (await op.call(ODD)).outcome == "satisfied"
    task = op.human_task(ODD)
    assert task is not None and [o.status for o in task.options] == ["satisfied", "not_satisfied"]
    with pytest.raises(PermanentFailure):
        adapters().create("augmentation.score", {"unexpected": 1})
