"""The retry rule of a case's sends comes from its result, not from a constant (phase 4)."""

from datetime import timedelta

from app.temporal.models import EvaluationResult
from app.temporal.workflows import MAX_BACKOFF, execute_retry


def test_the_policy_follows_the_cases_parameters() -> None:
    policy = execute_retry(EvaluationResult(max_attempts=3, retry_base_seconds=30))
    assert policy.maximum_attempts == 3
    assert policy.initial_interval == timedelta(seconds=30)
    assert policy.maximum_interval == MAX_BACKOFF
    assert policy.backoff_coefficient == 2.0


def test_a_zero_in_the_result_never_gives_a_policy_that_retries_forever() -> None:
    # 0 attempts means "unlimited" to Temporal: the rule must never produce it
    policy = execute_retry(EvaluationResult(max_attempts=0, retry_base_seconds=0))
    assert policy.maximum_attempts == 1
    assert policy.initial_interval == timedelta(seconds=1)
