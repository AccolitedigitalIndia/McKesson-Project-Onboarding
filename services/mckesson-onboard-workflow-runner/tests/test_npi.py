"""The NPI registry, called for real: the parser, the connector and the operation.

The registry is replaced by ``httpx.MockTransport`` answering with recorded-shape bodies (made-up
people and organizations), so nothing leaves the machine.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from integration_core import (
    AuthError,
    HttpTransport,
    PermanentError,
    RetryableError,
    RetryPolicy,
    UnexpectedResponseError,
)

from app.adapters.base import AdapterContext
from app.adapters.factory import default_adapters
from app.adapters.live import LiveAdapters
from app.adapters.npi.connector import NpiConnector, build_npi_connector
from app.adapters.npi.operation import NpiRegistryLookup
from app.adapters.npi.parsers import PARSERS, parse_v2_1
from app.clients import ServiceClients
from app.config import NpiSettings

CTX = AdapterContext(uuid.uuid4(), "OPP_1", uuid.uuid4(), idempotent=True)
NPI = "1467949560"

PERSON: dict[str, Any] = {
    "result_count": 1,
    "results": [
        {
            "number": NPI,
            "enumeration_type": "NPI-1",
            "basic": {
                "first_name": "JANE",
                "last_name": "DOE",
                "status": "A",
                "last_updated": "2023-03-17",
                "credential": "MD",
            },
            "addresses": [
                {
                    "address_purpose": "MAILING",
                    "address_1": "PO BOX 1",
                    "city": "ELSEWHERE",
                    "state": "OH",
                    "postal_code": "44100",
                },
                {
                    "address_purpose": "LOCATION",
                    "address_1": "3100 EUCLID AVE",
                    "city": "CLEVELAND",
                    "state": "OH",
                    "postal_code": "441152508",
                    "telephone_number": "216-000-0000",
                },
            ],
            "taxonomies": [
                {"code": "111", "desc": "Other", "primary": False},
                {"code": "207W00000X", "desc": "Ophthalmology", "primary": True},
            ],
            "endpoints": [],
            "identifiers": [],
        }
    ],
}
ORGANIZATION: dict[str, Any] = {
    "result_count": 1,
    "results": [
        {
            "number": NPI,
            "enumeration_type": "NPI-2",
            "basic": {"organization_name": "PATEL OPHTHALMOLOGY PC", "status": "A"},
            "addresses": [{"address_purpose": "LOCATION", "city": "AUSTIN", "state": "TX"}],
            "taxonomies": [{"code": "207W00000X", "desc": "Ophthalmology", "primary": True}],
        }
    ],
}
NOT_FOUND: dict[str, Any] = {"result_count": 0, "results": []}
REFUSED: dict[str, Any] = {"Errors": [{"description": "NPI must be 10 digits", "field": "number"}]}


# ------------------------------------------------------------------------------ the parser
def test_a_person_is_read_into_the_stable_answer() -> None:
    answer = parse_v2_1(PERSON)
    assert answer == {
        "npi": NPI,
        "enumeration_type": "NPI-1",
        "status": "A",
        "name": "JANE DOE",
        "primary_taxonomy": {"code": "207W00000X", "description": "Ophthalmology"},
        "location": {
            "address_1": "3100 EUCLID AVE",
            "city": "CLEVELAND",
            "state": "OH",
            "postal_code": "441152508",
        },
        "last_updated": "2023-03-17",
        "source": "npi_registry",
        "api_version": "2.1",
    }


def test_the_answer_does_not_copy_what_the_rules_do_not_need() -> None:
    text = json.dumps(parse_v2_1(PERSON))
    assert "216-000-0000" not in text and "PO BOX" not in text and "credential" not in text


def test_an_organization_is_named_by_its_organization_name() -> None:
    answer = parse_v2_1(ORGANIZATION)
    assert answer is not None and answer["name"] == "PATEL OPHTHALMOLOGY PC"
    assert answer["enumeration_type"] == "NPI-2"


def test_a_status_other_than_active_is_still_an_answer_and_is_carried() -> None:
    body = json.loads(json.dumps(PERSON))
    body["results"][0]["basic"]["status"] = "D"
    answer = parse_v2_1(body)
    assert answer is not None and answer["status"] == "D"


@pytest.mark.parametrize("body", [NOT_FOUND, {"result_count": 0}, {"results": []}])
def test_a_number_the_registry_does_not_know_is_none(body: dict[str, Any]) -> None:
    assert parse_v2_1(body) is None


def test_a_refused_request_is_a_permanent_error_without_the_registrys_text() -> None:
    with pytest.raises(PermanentError) as caught:
        parse_v2_1(REFUSED)
    assert caught.value.code == "refused" and "digits" not in str(caught.value)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ([], "not_an_object"),
        ("x", "not_an_object"),
        ({"foo": 1}, "missing_results"),
        ({"result_count": 1, "results": "x"}, "bad_results"),
        ({"result_count": 1, "results": ["x"]}, "bad_results"),
        ({"result_count": 1, "results": [{"basic": {}}]}, "missing_number"),
    ],
)
def test_an_answer_in_a_shape_we_cannot_read_is_unexpected(body: object, code: str) -> None:
    with pytest.raises(UnexpectedResponseError) as caught:
        parse_v2_1(body)
    assert caught.value.code == code


def test_unknown_fields_are_ignored_and_missing_optional_ones_are_none() -> None:
    answer = parse_v2_1({"result_count": 1, "results": [{"number": NPI, "new_field": {"a": 1}}]})
    assert answer is not None
    assert answer["npi"] == NPI
    assert answer["name"] is None and answer["location"] is None
    assert answer["primary_taxonomy"] is None and answer["status"] is None


def test_the_number_may_come_as_a_number() -> None:
    answer = parse_v2_1({"result_count": 1, "results": [{"number": 1467949560}]})
    assert answer is not None and answer["npi"] == NPI


def test_version_2_1_has_a_parser() -> None:
    assert PARSERS["2.1"] is parse_v2_1


# ------------------------------------------------------------------------------ the connector
class Registry:
    """A fake registry: answers in turn, remembers the requests."""

    def __init__(self, *answers: httpx.Response) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def json_answer(body: object, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def connector_for(registry: Registry, **overrides: Any) -> NpiConnector:
    settings = NpiSettings(max_retries=0, **overrides)
    http = httpx.AsyncClient(transport=httpx.MockTransport(registry))
    return build_npi_connector(settings, http)


async def test_the_request_names_the_version_and_the_number() -> None:
    registry = Registry(json_answer(PERSON))
    await connector_for(registry).find(NPI, CTX)
    request = registry.requests[0]
    assert request.method == "GET" and request.url.host == "npiregistry.cms.hhs.gov"
    assert request.url.params["version"] == "2.1" and request.url.params["number"] == NPI


async def test_a_changed_address_and_version_are_configuration() -> None:
    registry = Registry(json_answer(PERSON))
    connector = connector_for(registry, base_url="https://registry.example/v3/")
    with pytest.raises(RuntimeError, match="no parser"):
        connector_for(registry, api_version="9.9")
    await connector.find(NPI, CTX)
    assert registry.requests[0].url.host == "registry.example"
    assert registry.requests[0].url.path == "/v3/"


async def test_a_known_number_is_found_and_an_unknown_one_is_none() -> None:
    found = await connector_for(Registry(json_answer(PERSON))).find(NPI, CTX)
    assert found is not None and found["name"] == "JANE DOE"
    assert await connector_for(Registry(json_answer(NOT_FOUND))).find(NPI, CTX) is None


async def test_a_refusal_in_a_200_is_a_permanent_error() -> None:
    with pytest.raises(PermanentError):
        await connector_for(Registry(json_answer(REFUSED))).find(NPI, CTX)


async def test_an_answer_that_is_not_json_is_unexpected() -> None:
    registry = Registry(httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(UnexpectedResponseError) as caught:
        await connector_for(registry).find(NPI, CTX)
    assert caught.value.code == "not_json"


@pytest.mark.parametrize(("status", "error"), [(401, AuthError), (404, PermanentError)])
async def test_other_statuses_are_errors(status: int, error: type[Exception]) -> None:
    with pytest.raises(error):
        await connector_for(Registry(httpx.Response(status))).find(NPI, CTX)


async def test_an_outage_is_retryable_after_the_short_retries() -> None:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    registry = Registry(httpx.Response(503), httpx.Response(503), httpx.Response(200, json=PERSON))
    transport = HttpTransport(
        httpx.AsyncClient(transport=httpx.MockTransport(registry)),
        adapter="npi",
        retry=RetryPolicy(max_retries=1, jitter=False),
        sleep=sleep,
    )
    connector = NpiConnector(
        transport, base_url="https://x.example/", api_version="2.1", parser=parse_v2_1
    )
    with pytest.raises(RetryableError) as caught:
        await connector.find(NPI, CTX)
    assert caught.value.code == "http_503" and len(registry.requests) == 2 and slept == [0.5]


# ------------------------------------------------------------------------------ the operation
def adapters_with(registry: Registry, mode: str = "simulated"):  # type: ignore[no-untyped-def]
    return default_adapters(
        mode, ServiceClients.unconnected(), LiveAdapters(npi=connector_for(registry))
    )


async def test_a_found_number_is_recorded_and_the_npi_is_confirmed() -> None:
    operation = adapters_with(Registry(json_answer(PERSON))).create("npi.lookup", {"npi": NPI})
    result = await operation.call(CTX)
    assert result.outcome == "found" and result.data["found"] is True
    assert result.data["name"] == "JANE DOE" and result.identifiers == {"npi": NPI}


async def test_an_unknown_number_is_not_found() -> None:
    operation = adapters_with(Registry(json_answer(NOT_FOUND))).create("npi.lookup", {"npi": NPI})
    result = await operation.call(CTX)
    assert result.outcome == "not_found" and result.data == {"found": False}
    assert result.identifiers == {}


async def test_a_deactivated_number_is_found_with_its_status() -> None:
    body = json.loads(json.dumps(PERSON))
    body["results"][0]["basic"]["status"] = "D"
    operation = adapters_with(Registry(json_answer(body))).create("npi.lookup", {"npi": NPI})
    result = await operation.call(CTX)
    assert result.outcome == "found" and result.data["status"] == "D"


@pytest.mark.parametrize("npi", ["123", "abcdefghij", "12345678901", "Patel"])
async def test_a_number_that_cannot_be_an_npi_is_not_found_without_a_call(npi: str) -> None:
    registry = Registry(json_answer(PERSON))
    operation = adapters_with(registry).create("npi.lookup", {"npi": npi})
    result = await operation.call(CTX)
    assert result.outcome == "not_found" and result.data["reason"] == "invalid_npi_format"
    assert result.data["message"] == "NPI must be 10 digits" == result.note
    assert npi not in json.dumps(result.data) + result.note, "the number is never copied"
    assert registry.requests == []


async def test_a_failure_reaches_the_executor_as_an_integration_error() -> None:
    operation = adapters_with(Registry(httpx.Response(401))).create("npi.lookup", {"npi": NPI})
    with pytest.raises(AuthError):
        await operation.call(CTX)


# ------------------------------------------------------------------------------ the factory
@pytest.mark.parametrize("mode", ["off", "simulated", "manual"])
def test_live_replaces_the_simulated_lookup_in_every_mode(mode: str) -> None:
    factory = adapters_with(Registry(json_answer(PERSON)), mode)
    assert "npi.lookup" in factory.operations
    assert factory.is_mock("npi.lookup") is False and factory.is_live("npi.lookup")
    assert isinstance(factory.create("npi.lookup", {"npi": NPI}), NpiRegistryLookup)


def test_the_other_lookups_still_follow_the_mode() -> None:
    factory = adapters_with(Registry(json_answer(PERSON)))
    assert factory.is_mock("hibcc.lookup") is True and not factory.is_live("hibcc.lookup")
    assert "npi.lookup" not in default_adapters("off", ServiceClients.unconnected()).operations
    assert default_adapters("simulated", ServiceClients.unconnected()).is_mock("npi.lookup") is True


def test_a_live_operation_is_never_answered_by_a_person() -> None:
    factory = adapters_with(Registry(json_answer(PERSON)), "manual")
    assert factory.manual is True
    operation = factory.create("npi.lookup", {"npi": NPI})
    assert operation.human_task(CTX) is None


def test_the_failure_answer_of_a_lookup_names_its_event_and_field() -> None:
    factory = adapters_with(Registry(json_answer(PERSON)))
    assert factory.failure_answer("npi.lookup") == ("adapters.lookup.responded", "npi_failed")
    assert factory.failure_answer("hibcc.lookup") == ("adapters.lookup.responded", "hibcc_failed")
    assert factory.failure_answer("lexisnexis.lookup") == (
        "adapters.lookup.responded",
        "lexisnexis_failed",
    )


def test_an_operation_whose_failure_the_workflow_does_not_model_has_no_failure_answer() -> None:
    factory = default_adapters("simulated", ServiceClients.unconnected())
    assert factory.failure_answer("hibcc.request_hin") is None  # no answer event of its own
    assert factory.failure_answer("onboard.create_user") is None
    assert factory.failure_answer("no.such_operation") is None


async def test_an_answer_for_another_number_is_never_recorded_as_this_ones() -> None:
    other = "1000000004"
    with pytest.raises(UnexpectedResponseError) as caught:
        await connector_for(Registry(json_answer(PERSON))).find(other, CTX)
    assert caught.value.code == "wrong_number"
