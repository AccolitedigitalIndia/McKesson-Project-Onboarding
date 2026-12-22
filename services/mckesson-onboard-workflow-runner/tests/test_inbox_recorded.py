"""The Inbox tab says what an event recorded, not everything its type may record."""

from __future__ import annotations

from app.console.service import describe_prerequisite, describe_recorded

LOOKUP_VALUES = {
    "action_type": "record_values",
    "params": {
        "source": "lookup",
        "fields": [
            "lexisnexis_result",
            "hibcc_result",
            "npi_result",
            "lexisnexis_failed",
            "hibcc_failed",
            "npi_failed",
        ],
    },
}
LOOKUP_IDENTIFIERS = {
    "action_type": "record_identifier",
    "params": {"types": ["hin", "npi"], "status": "verified"},
}


def test_the_configuration_lists_everything_the_event_type_may_record() -> None:
    text = describe_prerequisite(LOOKUP_VALUES)
    assert "npi_result" in text and "hibcc_result" in text and "npi_failed" in text


def test_a_lookup_shows_only_its_own_answer() -> None:
    assert describe_recorded(LOOKUP_VALUES, ["npi_result"], ["npi"]) == "record values: npi_result"
    assert (
        describe_recorded(LOOKUP_IDENTIFIERS, ["npi_result"], ["npi"])
        == "record identifier: npi as verified"
    )


def test_a_lookup_that_found_nothing_to_identify_says_so() -> None:
    assert (
        describe_recorded(LOOKUP_IDENTIFIERS, ["hibcc_result"], [])
        == "record identifier: none in this event"
    )


def test_a_failure_shows_the_failure_field() -> None:
    assert describe_recorded(LOOKUP_VALUES, ["npi_failed"], []) == "record values: npi_failed"


def test_only_what_the_event_type_allows_is_shown() -> None:
    # a field the event carried but the type does not record is not "recorded"
    assert (
        describe_recorded(LOOKUP_VALUES, ["npi_result", "legal_name"], [])
        == "record values: npi_result"
    )
    assert describe_recorded(LOOKUP_IDENTIFIERS, [], ["salesforce_account"]) == (
        "record identifier: none in this event"
    )


def test_an_action_with_no_list_records_whatever_the_event_carried() -> None:
    anything = {"action_type": "record_values", "params": {"source": "sales"}}
    assert describe_recorded(anything, ["a", "b"], []) == "record values: a, b"
    assert describe_recorded(anything, [], []) == "record values: none in this event"


def test_other_actions_read_as_the_configuration_does() -> None:
    action = {"action_type": "create_tenant", "params": {}}
    assert describe_recorded(action, ["x"], ["y"]) == describe_prerequisite(action)
