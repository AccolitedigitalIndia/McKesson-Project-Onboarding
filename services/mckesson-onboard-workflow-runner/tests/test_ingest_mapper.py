"""The mapper: a source message becomes the canonical envelope, the same way every time."""

from __future__ import annotations

import pytest

from app.ingest.contract import SourceMessage
from app.ingest.mapper import UnmappableMessage, map_message, supported_types
from testing.ingest_helpers import DEDUPE_KEY, start_message


def parsed(**overrides: object) -> SourceMessage:
    return SourceMessage.model_validate({**start_message(), **overrides})


def test_the_start_message_maps_to_the_start_event() -> None:
    event = map_message(parsed())
    assert event.event_type == "salesforce.opportunity.secure_voc"
    assert event.subject.opportunity_id == "006-4411"
    assert event.customer_type == "independent_pharmacy"
    assert event.tenant is not None
    assert (event.tenant.name, event.tenant.salesforce_account_id) == (
        "Patel Ophthalmology",
        "001-4411",
    )
    assert event.contact is not None and event.contact.email == "dr.patel@example.invalid"
    assert event.occurred_at is not None and event.occurred_at.year == 2026
    assert event.values == {
        "legal_name": "Patel Ophthalmology",
        "address": {"line1": "100 Main St", "city": "Austin", "state": "TX", "zip": "78701"},
        "specialty": "ophthalmology",
        "est_drug_spend": 1250000,
        "services": ["technology"],
        "location_count": 3,
        "existing_customer": False,
        "primary_contact_email": "dr.patel@example.invalid",
    }
    assert event.identifiers == {"npi": "1234567893"}


def test_the_npi_is_trimmed_and_a_blank_or_missing_one_is_no_identifier() -> None:
    for npi, expected in ((" 1234567893 ", {"npi": "1234567893"}), ("  ", {}), (None, {})):
        data = {**start_message()["data"], "npi": npi}
        assert map_message(parsed(data=data)).identifiers == expected
    data = start_message()["data"]
    del data["npi"]
    assert map_message(parsed(data=data)).identifiers == {}


def test_the_same_message_gives_the_same_dedupe_key() -> None:
    assert map_message(parsed()).dedupe_key == map_message(parsed()).dedupe_key == DEDUPE_KEY


def test_the_key_is_the_opportunity_not_an_id_the_sender_made_up() -> None:
    """A MuleSoft retry or a flow that fires again is one event, whatever it carries as an id,
    and a message with no id at all is a message."""
    assert "id" not in start_message()
    assert map_message(parsed()).dedupe_key == DEDUPE_KEY
    assert map_message(parsed(id="evt-2")).dedupe_key == DEDUPE_KEY
    assert map_message(parsed(id="evt-3", occurred_at="2026-12-01T00:00:00Z")).dedupe_key == (
        DEDUPE_KEY
    )


def test_the_opportunity_id_is_trimmed_and_a_blank_one_is_refused() -> None:
    padded = {**start_message()["data"], "opportunity_id": " 006-4411 "}
    assert map_message(parsed(data=padded)).dedupe_key == DEDUPE_KEY
    blank = {**start_message()["data"], "opportunity_id": "   "}
    with pytest.raises(UnmappableMessage) as caught:
        map_message(parsed(data=blank))
    assert caught.value.code == "invalid_data"


def test_another_opportunity_is_another_event() -> None:
    data = {**start_message()["data"], "opportunity_id": "006-9999"}
    assert map_message(parsed(data=data)).dedupe_key != DEDUPE_KEY


def test_the_key_carries_no_personal_data_and_fits_the_runner_limit() -> None:
    key = map_message(parsed()).dedupe_key
    for value in ("Patel", "dr.patel", "example.invalid", "100 Main"):
        assert value not in key
    longest = {**start_message()["data"], "opportunity_id": "o" * 64}
    assert len(map_message(parsed(data=longest)).dedupe_key) <= 200


def test_a_value_that_is_missing_is_left_out_not_sent_as_null() -> None:
    data = start_message()["data"]
    del data["specialty"], data["services"]
    event = map_message(parsed(data=data))
    assert "specialty" not in event.values and "services" not in event.values


def test_a_field_the_mapper_does_not_read_is_ignored() -> None:
    data = {**start_message()["data"], "some_new_salesforce_field": "x"}
    assert map_message(parsed(data=data)).subject.opportunity_id == "006-4411"


def test_a_message_without_the_opportunity_is_unmappable() -> None:
    data = start_message()["data"]
    del data["opportunity_id"]
    with pytest.raises(UnmappableMessage) as caught:
        map_message(parsed(data=data))
    assert caught.value.code == "invalid_data"
    assert caught.value.detail == "opportunity_id"


def test_an_unmappable_message_never_carries_a_value() -> None:
    data = start_message()["data"]
    data["contact"]["email"] = 42  # wrong type: the error must not echo it, or the name
    with pytest.raises(UnmappableMessage) as caught:
        map_message(parsed(data=data))
    assert "42" not in caught.value.detail and "Patel" not in caught.value.detail
    assert "contact.email" in caught.value.detail


def test_an_event_type_that_is_not_mapped_is_unmappable() -> None:
    with pytest.raises(UnmappableMessage) as caught:
        map_message(parsed(type="salesforce.opportunity.edited"))
    assert caught.value.code == "unsupported_type"


def test_step_one_maps_only_the_start_event() -> None:
    assert supported_types() == {"salesforce.opportunity.secure_voc"}


@pytest.mark.parametrize(
    "bad",
    [
        {"schema_version": 2},
        {"type": "Not A Type"},
        {"unexpected": True},
    ],
)
def test_the_wrapper_is_strict(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        SourceMessage.model_validate({**start_message(), **bad})


MANDATORY = {"legal_name", "address", "primary_contact_email", "specialty", "location_count"}


def test_a_full_start_message_carries_every_mandatory_field_of_step_s01() -> None:
    """S01's fact ``mandatory_fields_present``: a missing one makes Sales a task. Keep in step."""
    assert MANDATORY <= set(map_message(parsed()).values)


def test_a_missing_legal_name_or_address_is_not_filled_in_from_another_field() -> None:
    data = start_message()["data"]
    del data["legal_name"], data["address"]
    values = map_message(parsed(data=data)).values
    assert "legal_name" not in values and "address" not in values


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("est_drug_spend", float("nan")),
        ("est_drug_spend", float("inf")),
        ("est_drug_spend", -1),
        ("contact.email", "not-an-email"),
        ("contact.email", "a b@example.invalid"),
    ],
)
def test_a_number_or_address_that_cannot_be_right_is_unmappable(field: str, bad: object) -> None:
    data = start_message()["data"]
    if "." in field:
        outer, inner = field.split(".")
        data[outer][inner] = bad
    else:
        data[field] = bad
    with pytest.raises(UnmappableMessage) as caught:
        map_message(parsed(data=data))
    assert caught.value.code == "invalid_data" and field in caught.value.detail


@pytest.mark.parametrize("sender_id", [90611, 1.5, True, "x" * 400, {"a": 1}, [1]])
def test_an_id_of_any_kind_never_refuses_a_message(sender_id: object) -> None:
    """The id is never read, so a numeric or long correlation id is not a reason to dead-letter."""
    assert map_message(parsed(id=sender_id)).dedupe_key == DEDUPE_KEY
