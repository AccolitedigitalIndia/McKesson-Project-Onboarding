from __future__ import annotations

import pytest

from onboard_jobs.settings import JobConfigError, inactive_days


def test_the_limit_is_read_from_the_environment() -> None:
    assert inactive_days({"INACTIVE_USER_DAYS": "90"}) == 90
    assert inactive_days({"INACTIVE_USER_DAYS": " 30 "}) == 30


@pytest.mark.parametrize("value", [None, "", "  "])
def test_a_missing_limit_is_refused_and_has_no_default(value: str | None) -> None:
    env = {} if value is None else {"INACTIVE_USER_DAYS": value}
    with pytest.raises(JobConfigError, match="not set"):
        inactive_days(env)


@pytest.mark.parametrize("value", ["abc", "9.5", "ninety"])
def test_a_limit_that_is_not_a_whole_number_is_refused(value: str) -> None:
    with pytest.raises(JobConfigError, match="whole number"):
        inactive_days({"INACTIVE_USER_DAYS": value})


@pytest.mark.parametrize("value", ["0", "-5"])
def test_a_limit_below_one_is_refused(value: str) -> None:
    with pytest.raises(JobConfigError, match="at least 1"):
        inactive_days({"INACTIVE_USER_DAYS": value})


def test_the_report_is_kept_30_days_unless_a_setting_says_otherwise() -> None:
    from onboard_jobs.settings import report_keep_days

    assert report_keep_days({}) == 30
    assert report_keep_days({"INACTIVE_REPORT_KEEP_DAYS": "7"}) == 7


@pytest.mark.parametrize("value", ["abc", "0", "-1"])
def test_a_bad_report_retention_is_refused(value: str) -> None:
    from onboard_jobs.settings import report_keep_days

    with pytest.raises(JobConfigError):
        report_keep_days({"INACTIVE_REPORT_KEEP_DAYS": value})
