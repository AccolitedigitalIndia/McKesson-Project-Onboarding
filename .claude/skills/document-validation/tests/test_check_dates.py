import json
from datetime import date

import check_dates
import pytest
from check_dates import (
    DateInputError,
    check_expiry,
    check_fiscal_years,
    check_months,
    check_projection,
    check_recent,
    merge_periods,
    parse_month_range,
    parse_period,
    time_checks_for,
)

TODAY = date(2026, 12, 15)  # the most recent full month is November 2026
EARLY = date(2026, 12, 5)  # inside the 10-day grace: October is accepted too


def d(text: str) -> date:
    return date.fromisoformat(text)


def period(start: str, end: str) -> tuple[date, date]:
    return d(start), d(end)


AUG = period("2026-08-01", "2026-08-31")
SEP = period("2026-09-01", "2026-09-30")
OCT = period("2026-10-01", "2026-10-31")
NOV = period("2026-11-01", "2026-11-30")


# --- time model -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "checks"),
    [
        ("lifetime", []),
        ("dated", ["recent_enough"]),
        ("periodic", ["period_covered", "recent_enough"]),
        ("annual", ["years_covered"]),
        ("forward", ["projection_covered"]),
        ("expiring", ["not_expired"]),
    ],
)
def test_time_checks_follow_the_time_model(model, checks):
    assert time_checks_for(model) == checks


def test_unknown_time_model_is_refused():
    with pytest.raises(DateInputError):
        time_checks_for("forever")


# --- document date (bank letter, line of credit letter) ---------------------------------------


def test_letter_dated_at_the_limit_is_recent():
    assert check_recent(d("2026-09-16"), TODAY, 90)["passed"] is True


def test_old_letter():
    result = check_recent(d("2026-09-15"), TODAY, 90)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_letter_dated_in_the_future():
    result = check_recent(d("2026-12-31"), TODAY, 90)
    assert result["passed"] is False
    assert result["reason"] == "date_in_future"


def test_letter_dated_today():
    assert check_recent(TODAY, TODAY, 90)["passed"] is True


def test_stale_brokerage_statement():
    assert check_recent(d("2026-09-30"), TODAY, 100)["passed"] is True
    assert check_recent(d("2026-06-30"), TODAY, 100)["reason"] == "too_old"


# --- months: the N most recent full months ----------------------------------------------------


def test_most_recent_full_month():
    result = check_months([NOV], 1, TODAY)
    assert result["passed"] is True
    assert (result["covered_from"], result["covered_to"]) == ("2026-11-01", "2026-11-30")
    assert result["gaps"] == []
    assert result["grace_used"] is False


def test_a_longer_statement_covers_the_month():
    assert check_months([period("2026-06-01", "2026-11-30")], 1, TODAY)["passed"] is True


def test_stale_statement():
    result = check_months([AUG], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_last_months_statement_is_stale_after_the_grace_days():
    result = check_months([OCT], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_last_months_statement_is_accepted_in_the_first_days_of_a_month():
    result = check_months([OCT], 1, EARLY)
    assert result["passed"] is True
    assert result["grace_used"] is True
    assert result["covered_to"] == "2026-10-31"
    # On the 11th the grace is over.
    assert check_months([OCT], 1, date(2026, 12, 11))["passed"] is False
    assert check_months([OCT], 1, date(2026, 12, 10))["passed"] is True


def test_the_newest_month_is_preferred_even_inside_the_grace():
    result = check_months([OCT, NOV], 1, EARLY)
    assert result["passed"] is True
    assert result["grace_used"] is False
    assert result["covered_from"] == "2026-11-01"


def test_part_of_the_month_is_not_enough():
    result = check_months([period("2026-11-01", "2026-11-20")], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_few"
    assert result["gaps"] == [{"from": "2026-11-21", "to": "2026-11-30"}]


def test_a_statement_cycle_off_the_calendar_month_cannot_be_decided():
    result = check_months([period("2026-10-15", "2026-11-14")], 1, TODAY)
    assert result["passed"] is None
    assert result["reason"] == "off_cycle"


def test_an_old_off_cycle_statement_is_stale_not_undecided():
    result = check_months([period("2026-08-15", "2026-09-14")], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_three_consecutive_most_recent_months():
    result = check_months([NOV, SEP, OCT], 3, TODAY)
    assert result["passed"] is True
    assert (result["covered_from"], result["covered_to"]) == ("2026-09-01", "2026-11-30")


def test_three_months_in_one_statement_and_overlapping_statements():
    assert check_months([period("2026-09-01", "2026-11-30")], 3, TODAY)["passed"] is True
    overlapping = [period("2026-09-01", "2026-10-15"), period("2026-10-10", "2026-11-30")]
    assert check_months(overlapping, 3, TODAY)["passed"] is True


def test_fewer_than_three_months():
    result = check_months([OCT, NOV], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_few"
    assert result["gaps"] == [{"from": "2026-09-01", "to": "2026-09-30"}]


def test_non_consecutive_months():
    result = check_months([AUG, SEP, NOV], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "gap"
    assert result["gaps"] == [{"from": "2026-10-01", "to": "2026-10-31"}]


def test_stale_months():
    result = check_months([period("2026-07-01", "2026-07-31"), AUG, SEP], 3, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_three_months_with_the_grace():
    assert check_months([AUG, SEP, OCT], 3, EARLY)["passed"] is True
    assert check_months([AUG, SEP, OCT], 3, TODAY)["passed"] is False


def test_period_ending_in_the_future():
    result = check_months([period("2026-11-01", "2026-12-31")], 1, TODAY)
    assert result["passed"] is False
    assert result["reason"] == "period_in_future"


def test_months_across_a_year_end():
    result = check_months([period("2026-11-01", "2027-01-31")], 3, date(2027, 2, 20))
    assert result["passed"] is True
    assert result["covered_from"] == "2026-11-01"


def test_months_input_errors():
    with pytest.raises(DateInputError):
        check_months([], 1, TODAY)
    with pytest.raises(DateInputError):
        check_months([NOV], 0, TODAY)
    with pytest.raises(DateInputError):
        parse_period("2026-09-30:2026-09-01")
    with pytest.raises(DateInputError):
        parse_period("2026-09-01")


def test_merge_joins_touching_periods():
    assert merge_periods([OCT, SEP]) == [period("2026-09-01", "2026-10-31")]


# --- fiscal years -----------------------------------------------------------------------------

FY25, FY24, FY23 = d("2025-12-31"), d("2024-12-31"), d("2023-12-31")


def test_two_most_recent_fiscal_years():
    result = check_fiscal_years([FY24, FY25], TODAY)
    assert result["passed"] is True
    assert result["required_year_ends"] == ["2024-12-31", "2025-12-31"]
    assert (result["covered_from"], result["covered_to"]) == ("2024-01-01", "2025-12-31")


def test_one_year_for_a_business_of_two_or_more_years():
    result = check_fiscal_years([FY25], TODAY, open_date=d("2019-04-01"))
    assert result["passed"] is False
    assert result["reason"] == "missing_year"
    assert result["missing_year_ends"] == ["2024-12-31"]
    assert result["gaps"] == [{"from": "2024-01-01", "to": "2024-12-31"}]


def test_old_years_are_stale():
    result = check_fiscal_years([FY23, d("2022-12-31")], TODAY)
    assert result["passed"] is False
    assert result["reason"] == "too_old"


def test_a_business_open_for_one_full_year_needs_one():
    result = check_fiscal_years([FY25], TODAY, open_date=d("2024-06-01"))
    assert result["passed"] is True
    assert result["required"] == 1
    assert result["required_year_ends"] == ["2025-12-31"]


def test_a_business_with_no_full_fiscal_year_cannot_be_decided():
    result = check_fiscal_years([d("2026-06-30")], TODAY, open_date=d("2026-03-01"))
    assert result["passed"] is None
    assert result["reason"] == "no_full_year_since_opening"


def test_an_interim_date_is_not_a_fiscal_year_end():
    result = check_fiscal_years([d("2026-06-30")], TODAY)
    assert result["passed"] is False
    assert result["not_a_fiscal_year_end"] == ["2026-06-30"]
    assert result["missing_year_ends"] == ["2024-12-31", "2025-12-31"]


def test_a_non_calendar_fiscal_year():
    june = (6, 30)
    result = check_fiscal_years([d("2026-06-30"), d("2025-06-30")], TODAY, fiscal_year_end=june)
    assert result["passed"] is True
    assert result["covered_from"] == "2024-07-01"
    assert check_fiscal_years([FY25, FY24], TODAY, fiscal_year_end=june)["passed"] is False


def test_earlier_years_are_accepted_just_after_a_year_end():
    in_february = date(2027, 2, 15)
    result = check_fiscal_years([FY25, FY24], in_february)
    assert result["passed"] is True
    assert result["grace_used"] is True
    # After the grace the newest year is required.
    assert check_fiscal_years([FY25, FY24], date(2027, 5, 1))["passed"] is False
    newest = check_fiscal_years([d("2026-12-31"), FY25], in_february)
    assert newest["passed"] is True
    assert newest["grace_used"] is False


def test_a_fiscal_year_ending_at_the_end_of_february():
    result = check_fiscal_years(
        [d("2024-02-29"), d("2025-02-28")], date(2025, 9, 1), fiscal_year_end=(2, 29)
    )
    assert result["passed"] is True


def test_fiscal_years_input_errors():
    with pytest.raises(DateInputError):
        check_fiscal_years([], TODAY)
    with pytest.raises(DateInputError):
        check_dates.parse_month_day("13-01")
    future = check_fiscal_years([d("2026-12-31")], TODAY)
    assert future["reason"] == "date_in_future"


# --- projection -------------------------------------------------------------------------------

APPLICATION = d("2026-12-01")


def test_twelve_months_starting_near_the_application_date():
    result = check_projection(parse_month_range("2027-01:2027-12"), APPLICATION)
    assert result["passed"] is True
    assert (result["covered_from"], result["covered_to"]) == ("2027-01-01", "2027-12-31")


def test_fewer_than_twelve_months():
    result = check_projection(parse_month_range("2027-01:2027-09"), APPLICATION)
    assert result["passed"] is False
    assert result["reason"] == "too_few_months"


def test_a_missing_month_breaks_the_run():
    months = [m for m in parse_month_range("2027-01:2028-01") if m != d("2027-06-01")]
    result = check_projection(months, APPLICATION)
    assert result["passed"] is False
    assert result["gaps"] == [{"from": "2027-06-01", "to": "2027-06-30"}]


def test_historical_months_are_not_a_projection():
    result = check_projection(parse_month_range("2025-01:2025-12"), APPLICATION)
    assert result["passed"] is False
    assert result["reason"] == "not_near_application_date"
    assert "history" in result["detail"]


def test_a_projection_that_starts_too_late():
    result = check_projection(parse_month_range("2027-06:2028-05"), APPLICATION)
    assert result["passed"] is False
    assert result["reason"] == "not_near_application_date"


@pytest.mark.parametrize("first", ["2026-09", "2026-12", "2027-03"])
def test_start_within_three_months_either_side(first):
    year, month = (int(part) for part in first.split("-"))
    last = f"{year + (month + 10) // 12}-{(month + 10) % 12 + 1:02d}"
    assert check_projection(parse_month_range(f"{first}:{last}"), APPLICATION)["passed"] is True


def test_more_than_twelve_months_passes_when_a_run_starts_in_the_window():
    result = check_projection(parse_month_range("2026-01:2027-12"), APPLICATION)
    assert result["passed"] is True


# --- expiry (kept for types added later) ------------------------------------------------------


def test_expiry():
    assert check_expiry(d("2026-12-14"), TODAY)["reason"] == "expired"
    assert check_expiry(TODAY, TODAY)["passed"] is True
    assert check_expiry(d("2028-01-01"), TODAY, valid_from=d("2027-01-01"))["reason"] == (
        "not_yet_valid"
    )


# --- command line -----------------------------------------------------------------------------


def run(capsys, *argv):
    code = check_dates.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def test_cli_months(capsys):
    code, out = run(
        capsys,
        "months",
        "--months",
        "1",
        "--period",
        "2026-11-01:2026-11-30",
        "--today",
        "2026-12-15",
    )
    assert code == 0
    assert out["passed"] is True
    assert out["today"] == "2026-12-15"


def test_cli_fiscal_years(capsys):
    code, out = run(
        capsys,
        "fiscal-years",
        "--year-end",
        "2025-12-31",
        "--year-end",
        "2024-12-31",
        "--open-date",
        "2019-04-01",
        "--today",
        "2026-12-15",
    )
    assert code == 0
    assert out["passed"] is True


def test_cli_projection_takes_a_range_or_months(capsys):
    _, by_range = run(
        capsys, "projection", "--range", "2027-01:2027-12", "--application-date", "2026-12-01"
    )
    months = [arg for m in range(1, 13) for arg in ("--month", f"2027-{m:02d}")]
    _, by_month = run(capsys, "projection", *months, "--application-date", "2026-12-01")
    assert by_range["passed"] is True
    assert by_month["passed"] is True


def test_cli_document_date_and_recency_defaults(capsys):
    _, letter = run(capsys, "document-date", "--date", "2026-08-01", "--today", "2026-12-15")
    _, statement = run(capsys, "recency", "--period-end", "2026-09-30", "--today", "2026-12-15")
    assert letter["passed"] is False  # 90-day default
    assert statement["passed"] is True  # 100-day default


def test_cli_bad_date_exits_2(capsys):
    code, out = run(capsys, "document-date", "--date", "31/12/2026")
    assert code == 2
    assert "error" in out
