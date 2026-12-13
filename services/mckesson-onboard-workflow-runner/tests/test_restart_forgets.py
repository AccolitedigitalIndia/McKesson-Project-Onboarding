"""A restart makes the events of the step's earlier run stop counting (events_that_count), and its
params say what to forget and clear."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.repository.view import events_that_count
from app.runtime.actions.restart import RestartStepParams

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


S01_RESTART = ("onboard.setup.restarted", ["onboard.%"])


def test_nothing_is_forgotten_before_a_restart() -> None:
    arrived = {"onboard.user.created": at(1), "adapters.lookup.responded": at(2)}
    assert events_that_count(arrived, [S01_RESTART]) == sorted(arrived)


def test_events_of_the_earlier_run_stop_counting() -> None:
    arrived = {
        "onboard.user.created": at(1),
        "onboard.setup.restarted": at(5),
        "adapters.lookup.responded": at(2),
    }
    # the pattern lists only onboard.*: the lookup answer still counts, the restart event too
    assert events_that_count(arrived, [S01_RESTART]) == [
        "adapters.lookup.responded",
        "onboard.setup.restarted",
    ]


def test_an_event_that_came_again_after_the_restart_counts() -> None:
    arrived = {"onboard.user.created": at(6), "onboard.setup.restarted": at(5)}
    assert events_that_count(arrived, [S01_RESTART]) == sorted(arrived)


def test_a_restart_can_name_any_event_types() -> None:
    rule = ("onboard.invitation.resend_requested", ["okta.invitation.%", "workflow.timer.s02_%"])
    arrived = {
        "okta.invitation.sent": at(1),
        "workflow.timer.s02_reminder.due": at(2),
        "portal.customer.signed_in": at(3),
        "onboard.invitation.resend_requested": at(9),
    }
    assert events_that_count(arrived, [rule]) == [
        "onboard.invitation.resend_requested",
        "portal.customer.signed_in",
    ]


def test_a_rule_whose_restart_has_not_happened_forgets_nothing() -> None:
    arrived = {"okta.invitation.sent": at(1)}
    rule = ("onboard.invitation.resend_requested", ["okta.invitation.%"])
    assert events_that_count(arrived, [rule]) == ["okta.invitation.sent"]


def test_params_default_to_forgetting_and_clearing_nothing() -> None:
    p = RestartStepParams(step="S02")
    assert p.forget_events == [] and p.clear_values == [] and p.reset_values == []


def test_params_refuse_an_unknown_key() -> None:
    with pytest.raises(ValidationError):
        RestartStepParams(step="S02", forget="x")  # type: ignore[call-arg]
