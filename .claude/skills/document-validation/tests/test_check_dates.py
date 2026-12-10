import json
from datetime import date

import check_dates
import pytest
from check_dates import (
    DateInputError,
    check_coverage,
    check_expiry,
    check_recency,
    merge_periods,
    parse_period,
    time_checks_for,
)

TODAY = date(2026, 12, 10)


def period(start: str, end: str) -> tuple[date, date]:
    return date.fromisoformat(start), date.fromisoformat(end)


SEP = period("2026-09-01", "2026-09-30")
OCT = period("2026-10-01", "2026-10-31")
NOV = period("2026-11-01", "2026-11-30")


# --- time model -------------------------------------------------------------------------------


def test_lifetime_gets_no_time_check_even_with_a_duration():
    assert time_checks_for("lifetime") == []
    assert time_checks_for("lifetime", duration_given=True) == []


def test_expiring_gets_expiry_only_and_never_a_period_check():
    assert time_checks_for("expiring") == ["not_expired"]
    assert time_checks_for("expiring", duration_given=True) == ["not_expired"]


def test_periodic_gets_recency_and_coverage_only_with_a_duration():
    assert time_checks_for("periodic") == ["recent_enough"]
    assert time_checks_for("periodic", duration_given=True) == ["recent_enough", "period_covered"]


def test_unknown_time_model_is_refused():
    with pytest.raises(DateInputError):
        time_checks_for("forever")


# --- expiry -----------------------------------------------------------------------------------


def test_expired():
    result = check_expiry(date(2026, 12, 9), TODAY)
    assert result["passed"] is False
    assert result["reason"] == "expired"


def test_expiring_today_is_still_valid():
    result = check_expiry(TODAY, TODAY)
    assert result["passed"] is True
    assert "today" in result["detail"]


def test_not_expired():
    assert check_expiry(date(2027, 6, 30), TODAY)["passed"] is True


def test_not_yet_valid():
    result = check_expiry(date(2028, 1, 1), TODAY, valid_from=date(2027, 1, 1))
    assert result["passed"] is False
    assert result["reason"] == "not_yet_valid"


def test_valid_from_today_is_valid():
    assert check_expiry(date(2028, 1, 1), TODAY, valid_from=TODAY)["passed"] is True


# --- recency ----------------------------------------------------------------------------------


def test_recent_enough_at_the_limit():
    assert check_recency(date(2026, 10, 26), TODAY, 45)["passed"] is True


def test_too_old_one_day_past_the_limit():
    result = check_recency(date(2026, 10, 25), TODAY, 45)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_period_ending_in_the_future_fails():
    result = check_recency(date(2026, 12, 31), TODAY)
    assert result["passed"] is False
    assert result["reason"] == "period_in_future"


# --- coverage ---------------------------------------------------------------------------------


def test_exact_fit_three_monthly_statements():
    result = check_coverage([SEP, OCT, NOV], 3, TODAY)
    assert result["passed"] is True
    assert result["covered_from"] == "2026-09-01"
    assert result["covered_to"] == "2026-11-30"
    assert result["gaps"] == []


def test_order_of_the_statements_does_not_matter():
    assert check_coverage([NOV, SEP, OCT], 3, TODAY)["passed"] is True


def test_gap_between_statements():
    result = check_coverage([SEP, NOV], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "gap"
    assert result["gaps"] == [{"from": "2026-10-01", "to": "2026-10-31"}]
    assert result["covered_months"] == 1


def test_partial_gap_inside_a_month():
    result = check_coverage([SEP, period("2026-10-05", "2026-10-31"), NOV], 3, TODAY)
    assert result["passed"] is False
    assert result["gaps"] == [{"from": "2026-10-01", "to": "2026-10-04"}]


def test_overlapping_statements():
    result = check_coverage(
        [period("2026-09-01", "2026-10-15"), period("2026-10-10", "2026-11-30")], 3, TODAY
    )
    assert result["passed"] is True
    assert result["gaps"] == []


def test_too_few_months_is_too_short_not_a_gap():
    result = check_coverage([OCT, NOV], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_short"
    assert result["gaps"] == [{"from": "2026-09-01", "to": "2026-09-30"}]


def test_period_that_ends_too_long_ago():
    old = [period("2026-06-01", "2026-06-30"), period("2026-07-01", "2026-08-31")]
    result = check_coverage(old, 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"
    assert result["gaps"] == []


def test_three_months_met_by_a_six_month_statement():
    result = check_coverage([period("2026-06-01", "2026-11-30")], 3, TODAY)
    assert result["passed"] is True
    assert result["covered_months"] == 6
    assert result["covered_from"] == "2026-06-01"


def test_partial_months_do_not_count():
    result = check_coverage([period("2026-09-15", "2026-12-05")], 3, TODAY)
    assert result["passed"] is False
    assert result["covered_months"] == 2  # October and November only
    assert result["gaps"] == [{"from": "2026-09-01", "to": "2026-09-14"}]


def test_no_full_month_at_all():
    result = check_coverage([period("2026-11-10", "2026-11-25")], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "no_full_month"


def test_coverage_across_a_year_end_and_february():
    result = check_coverage([period("2027-12-01", "2028-02-29")], 3, date(2028, 3, 10))
    assert result["passed"] is True
    assert result["covered_to"] == "2028-02-29"


def test_statement_ending_in_the_future_fails_coverage():
    result = check_coverage([SEP, OCT, period("2026-11-01", "2026-12-31")], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "period_in_future"


def test_coverage_input_errors():
    with pytest.raises(DateInputError):
        check_coverage([], 3, TODAY)
    with pytest.raises(DateInputError):
        check_coverage([SEP], 0, TODAY)
    with pytest.raises(DateInputError):
        parse_period("2026-09-30:2026-09-01")
    with pytest.raises(DateInputError):
        parse_period("2026-09-01")


def test_merge_joins_touching_periods():
    assert merge_periods([OCT, SEP]) == [period("2026-09-01", "2026-10-31")]


# --- command line -----------------------------------------------------------------------------


def test_cli_coverage(capsys):
    code = check_dates.main(
        [
            "coverage",
            "--months",
            "3",
            "--period",
            "2026-09-01:2026-09-30",
            "--period",
            "2026-10-01:2026-10-31",
            "--period",
            "2026-11-01:2026-11-30",
            "--today",
            "2026-12-10",
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["passed"] is True
    assert out["today"] == "2026-12-10"


def test_cli_bad_date_exits_2(capsys):
    assert check_dates.main(["expiry", "--expiry-date", "31/12/2026"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)
