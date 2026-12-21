"""Date arithmetic for document validation.

Usage:
    python check_dates.py time-checks   --time-model MODEL
    python check_dates.py document-date --date D [--max-age-days 90] [--today D]
    python check_dates.py recency       --period-end D [--max-age-days 100] [--today D]
    python check_dates.py months        --months N --period START:END [--period START:END ...]
                                        [--grace-days 10] [--today D]
    python check_dates.py fiscal-years  --year-end D [--year-end D ...] [--years 2]
                                        [--fiscal-year-end MM-DD] [--open-date D]
                                        [--grace-days 90] [--today D]
    python check_dates.py projection    (--range YYYY-MM:YYYY-MM | --month YYYY-MM ...)
                                        [--application-date D] [--required 12]
                                        [--near-months 3] [--today D]
    python check_dates.py expiry        --expiry-date D [--valid-from D] [--today D]

Dates are YYYY-MM-DD. --today defaults to the current date and exists so a run can be repeated
for a fixed validation date. Output is one JSON object with "passed": true, false, or null when
the rule cannot decide (the skill then gives needs_review). Exit code 0 when the check ran, 2
when the input is wrong.

Rules (the limits are proposed, pending Credit: see references/document-types.md):
- document-date: a dated document (a bank letter) is recent when its date is no more than
  --max-age-days before today, and not in the future.
- recency: the same rule for the end of a statement period (a brokerage statement).
- months: the periods together must cover the N most recent full calendar months, with no gap.
  The most recent full month is the calendar month before today's. In the first --grace-days
  days of a month the window one month earlier is also accepted, because the newest statement
  may not be out yet. Periods that are long enough and recent enough but do not follow calendar
  months (a cycle from the 15th to the 14th) cannot be decided: "passed" is null.
- fiscal-years: the year ends given must include the --years most recent fiscal year ends before
  today. In the first --grace-days days after a year end, the years before it are also accepted.
  A business that opened later needs only the fiscal years it was open at the start of; with no
  such year, "passed" is null.
- projection: --required consecutive months, the first within --near-months months of the
  application date.
- expiry: valid through the expiry date. No catalog type uses it today.

Standard library only.
"""

from __future__ import annotations

import argparse
import calendar
import json
import sys
from datetime import date, timedelta
from typing import Any

TIME_MODELS = ("lifetime", "dated", "periodic", "annual", "forward", "expiring")
TIME_CHECKS = {
    "lifetime": [],
    "dated": ["recent_enough"],
    "periodic": ["period_covered", "recent_enough"],
    "annual": ["years_covered"],
    "forward": ["projection_covered"],
    "expiring": ["not_expired"],
}
LETTER_MAX_AGE_DAYS = 90
STATEMENT_MAX_AGE_DAYS = 100
MONTH_GRACE_DAYS = 10
YEAR_GRACE_DAYS = 90
PROJECTION_MONTHS = 12
PROJECTION_NEAR_MONTHS = 3
ONE_DAY = timedelta(days=1)

Period = tuple[date, date]


class DateInputError(ValueError):
    """Input the checks refuse (bad date, end before start, unknown time model)."""


# --- parsing ----------------------------------------------------------------------------------


def parse_date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise DateInputError(f"{name} must be a date as YYYY-MM-DD") from exc


def parse_period(value: str) -> Period:
    start_text, sep, end_text = value.partition(":")
    if not sep:
        raise DateInputError("a period is START:END, for example 2026-11-01:2026-11-30")
    start, end = parse_date("period start", start_text), parse_date("period end", end_text)
    if end < start:
        raise DateInputError("a period cannot end before it starts")
    return start, end


def parse_month(value: str) -> date:
    """YYYY-MM as the first day of that month."""
    try:
        year, month = value.split("-")
        return date(int(year), int(month), 1)
    except ValueError as exc:
        raise DateInputError("a month is YYYY-MM, for example 2027-01") from exc


def parse_month_range(value: str) -> list[date]:
    first_text, sep, last_text = value.partition(":")
    if not sep:
        raise DateInputError("a range is YYYY-MM:YYYY-MM, for example 2027-01:2027-12")
    first, last = parse_month(first_text), parse_month(last_text)
    if last < first:
        raise DateInputError("a range cannot end before it starts")
    months = [first]
    while months[-1] < last:
        months.append(_add_months(months[-1], 1))
    return months


def parse_month_day(value: str) -> tuple[int, int]:
    try:
        month, day = (int(part) for part in value.split("-"))
        date(2024, month, day)  # 2024 is a leap year, so 02-29 is accepted
    except ValueError as exc:
        raise DateInputError("a fiscal year end is MM-DD, for example 12-31") from exc
    return month, day


# --- month arithmetic -------------------------------------------------------------------------


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _add_months(first: date, count: int) -> date:
    index = first.year * 12 + (first.month - 1) + count
    return date(index // 12, index % 12 + 1, 1)


def _month_end(first: date) -> date:
    return _add_months(_month_start(first), 1) - ONE_DAY


def _year_end(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def merge_periods(periods: list[Period]) -> list[Period]:
    """Union of the periods. Periods that overlap or touch (next day) become one."""
    merged: list[Period] = []
    for start, end in sorted(periods):
        if merged and start <= merged[-1][1] + ONE_DAY:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _covered(merged: list[Period], start: date, end: date) -> bool:
    return any(block_start <= start and end <= block_end for block_start, block_end in merged)


def _gaps(merged: list[Period], start: date, end: date) -> list[dict[str, str]]:
    gaps: list[dict[str, str]] = []
    cursor = start
    for block_start, block_end in merged:
        if block_end < cursor:
            continue
        if block_start > end:
            break
        if block_start > cursor:
            gaps.append({"from": cursor.isoformat(), "to": (block_start - ONE_DAY).isoformat()})
        cursor = max(cursor, block_end + ONE_DAY)
    if cursor <= end:
        gaps.append({"from": cursor.isoformat(), "to": end.isoformat()})
    return gaps


# --- checks -----------------------------------------------------------------------------------


def time_checks_for(time_model: str) -> list[str]:
    """The time checks a document of this time model may carry. The time model alone decides."""
    if time_model not in TIME_CHECKS:
        raise DateInputError(f"time model must be one of: {', '.join(TIME_MODELS)}")
    return list(TIME_CHECKS[time_model])


def check_recent(
    day: date, today: date, max_age_days: int, what: str = "document date"
) -> dict[str, Any]:
    """Is one date (a letter's date, a statement's end) recent enough?"""
    if max_age_days < 0:
        raise DateInputError("max-age-days cannot be negative")
    if day > today:
        return {
            "check": "recent_enough",
            "passed": False,
            "reason": "date_in_future",
            "detail": f"{what} {day.isoformat()} is after {today.isoformat()}",
        }
    age = (today - day).days
    passed = age <= max_age_days
    return {
        "check": "recent_enough",
        "passed": passed,
        "reason": None if passed else "too_old",
        "detail": f"{what} {day.isoformat()}, {age} day(s) ago (limit {max_age_days})",
    }


def check_months(
    periods: list[Period],
    required_months: int,
    today: date,
    grace_days: int = MONTH_GRACE_DAYS,
) -> dict[str, Any]:
    """Do the periods cover the `required_months` most recent full calendar months?"""
    if required_months < 1:
        raise DateInputError("months must be 1 or more")
    if not periods:
        raise DateInputError("give at least one period")
    latest_month = _add_months(_month_start(today), -1)
    window = (_add_months(latest_month, -(required_months - 1)), _month_end(latest_month))
    result: dict[str, Any] = {
        "check": "period_covered",
        "unit": "months",
        "required": required_months,
        "window_from": window[0].isoformat(),
        "window_to": window[1].isoformat(),
        "covered_from": None,
        "covered_to": None,
        "gaps": [],
        "grace_used": False,
        "passed": False,
        "reason": None,
        "detail": "",
    }
    latest_end = max(end for _, end in periods)
    if latest_end > today:
        result["reason"] = "period_in_future"
        result["detail"] = f"a period ends {latest_end.isoformat()}, after {today.isoformat()}"
        return result

    merged = merge_periods(periods)
    windows = [(window, False)]
    if today.day <= grace_days:
        earlier = (_add_months(window[0], -1), _month_end(_add_months(latest_month, -1)))
        windows.append((earlier, True))
    for (start, end), grace in windows:
        if _covered(merged, start, end):
            result.update(
                covered_from=start.isoformat(),
                covered_to=end.isoformat(),
                grace_used=grace,
                passed=True,
                detail=f"covers {start.isoformat()} to {end.isoformat()}"
                + (" (earlier month accepted: first days of the month)" if grace else ""),
            )
            if grace:
                result["window_from"], result["window_to"] = start.isoformat(), end.isoformat()
            return result

    # Not covered. Explain against the standard window. A period is stale when it ends before
    # the last month of the earliest window that would have been accepted.
    start, end = window
    earliest_recent = _month_start(windows[-1][0][1])
    last_block = merged[-1]
    result["covered_from"], result["covered_to"] = (
        last_block[0].isoformat(),
        last_block[1].isoformat(),
    )
    result["gaps"] = _gaps(merged, start, end)
    block_long_enough = (
        _add_months_to_day(last_block[0], required_months) - ONE_DAY <= last_block[1]
    )
    if latest_end < earliest_recent:
        result["reason"] = "too_old"
        result["detail"] = (
            f"the latest period ends {latest_end.isoformat()}, before the most recent full "
            f"month ({start.isoformat()} to {end.isoformat()} required)"
        )
    elif block_long_enough:
        # Long enough and recent, but not on calendar months: a statement cycle.
        result["passed"] = None
        result["reason"] = "off_cycle"
        result["detail"] = (
            f"the periods run {last_block[0].isoformat()} to {last_block[1].isoformat()}: long "
            f"enough and recent, but not the calendar months {start.isoformat()} to "
            f"{end.isoformat()}. Confirm these are the most recent statements."
        )
    else:
        internal = any(gap["from"] > merged[0][0].isoformat() for gap in result["gaps"])
        result["reason"] = "gap" if internal and len(merged) > 1 else "too_few"
        result["detail"] = (
            f"{start.isoformat()} to {end.isoformat()} required; missing "
            + ", ".join(f"{gap['from']} to {gap['to']}" for gap in result["gaps"])
        )
    return result


def _add_months_to_day(day: date, count: int) -> date:
    """The same day of the month `count` months later (clamped to the month's length)."""
    first = _add_months(_month_start(day), count)
    return first.replace(day=min(day.day, calendar.monthrange(first.year, first.month)[1]))


def check_fiscal_years(
    year_ends: list[date],
    today: date,
    years: int = 2,
    fiscal_year_end: tuple[int, int] = (12, 31),
    open_date: date | None = None,
    grace_days: int = YEAR_GRACE_DAYS,
) -> dict[str, Any]:
    """Do the documents cover the `years` most recent fiscal years?"""
    if years < 1:
        raise DateInputError("years must be 1 or more")
    if not year_ends:
        raise DateInputError("give at least one year end")
    month, day = fiscal_year_end
    latest = _year_end(today.year, month, day)
    if latest >= today:
        latest = _year_end(today.year - 1, month, day)

    def window(last: date) -> list[date]:
        ends = [_year_end(last.year - back, month, day) for back in range(years)]
        if open_date is not None:
            # A fiscal year counts only if the business was open when it started.
            ends = [
                end for end in ends if open_date <= _year_end(end.year - 1, month, day) + ONE_DAY
            ]
        return sorted(ends)

    windows = [(window(latest), False)]
    if (today - latest).days <= grace_days:
        windows.append((window(_year_end(latest.year - 1, month, day)), True))

    given = sorted(set(year_ends))
    off_year = [end.isoformat() for end in given if (end.month, end.day) != _md(end, month, day)]
    result: dict[str, Any] = {
        "check": "years_covered",
        "unit": "fiscal_years",
        "required": years,
        "required_year_ends": [end.isoformat() for end in windows[0][0]],
        "given_year_ends": [end.isoformat() for end in given],
        "not_a_fiscal_year_end": off_year,
        "missing_year_ends": [],
        "covered_from": None,
        "covered_to": None,
        "gaps": [],
        "grace_used": False,
        "passed": False,
        "reason": None,
        "detail": "",
    }
    if max(given) > today:
        result["reason"] = "date_in_future"
        result["detail"] = f"a year end {max(given).isoformat()} is after {today.isoformat()}"
        return result
    if not windows[0][0]:
        result["passed"] = None
        result["reason"] = "no_full_year_since_opening"
        result["detail"] = (
            f"the business opened {open_date.isoformat() if open_date else '?'} and has no full "
            "fiscal year yet. Statements since opening are needed; a person must judge them."
        )
        return result

    for needed, grace in windows:
        if needed and all(end in given for end in needed):
            first_start = _year_end(needed[0].year - 1, month, day) + ONE_DAY
            result.update(
                required_year_ends=[end.isoformat() for end in needed],
                required=len(needed),
                covered_from=first_start.isoformat(),
                covered_to=needed[-1].isoformat(),
                grace_used=grace,
                passed=True,
                detail="covers the fiscal year(s) ending "
                + ", ".join(end.isoformat() for end in needed)
                + (" (earlier years accepted: the latest year ended recently)" if grace else ""),
            )
            return result

    needed = windows[0][0]
    missing = [end for end in needed if end not in given]
    result["required"] = len(needed)
    result["missing_year_ends"] = [end.isoformat() for end in missing]
    result["gaps"] = [
        {
            "from": (_year_end(end.year - 1, month, day) + ONE_DAY).isoformat(),
            "to": end.isoformat(),
        }
        for end in missing
    ]
    stale = max(given) < needed[0]
    result["reason"] = "too_old" if stale else "missing_year"
    result["detail"] = "missing the fiscal year(s) ending " + ", ".join(
        end.isoformat() for end in missing
    )
    return result


def _md(end: date, month: int, day: int) -> tuple[int, int]:
    expected = _year_end(end.year, month, day)
    return expected.month, expected.day


def check_projection(
    months: list[date],
    application_date: date,
    required: int = PROJECTION_MONTHS,
    near_months: int = PROJECTION_NEAR_MONTHS,
) -> dict[str, Any]:
    """Do the projected months give `required` consecutive months starting near the application?"""
    if required < 1:
        raise DateInputError("required must be 1 or more")
    if not months:
        raise DateInputError("give at least one month")
    shown = sorted({_month_start(month) for month in months})
    application_month = _month_start(application_date)
    earliest = _add_months(application_month, -near_months)
    latest = _add_months(application_month, near_months)
    result: dict[str, Any] = {
        "check": "projection_covered",
        "unit": "projected_months",
        "required": required,
        "months_shown": len(shown),
        "start_allowed_from": earliest.strftime("%Y-%m"),
        "start_allowed_to": latest.strftime("%Y-%m"),
        "covered_from": None,
        "covered_to": None,
        "gaps": [],
        "passed": False,
        "reason": None,
        "detail": "",
    }
    # The longest run of consecutive months.
    best: list[date] = []
    run: list[date] = []
    for month in shown:
        run = [*run, month] if run and month == _add_months(run[-1], 1) else [month]
        if len(run) > len(best):
            best = run
    result["covered_from"] = best[0].isoformat()
    result["covered_to"] = _month_end(best[-1]).isoformat()
    result["gaps"] = _gaps(
        [(month, _month_end(month)) for month in shown], shown[0], _month_end(shown[-1])
    )
    if len(best) < required:
        result["reason"] = "too_few_months"
        result["detail"] = f"{len(best)} consecutive month(s) shown, {required} required"
    elif not any(earliest <= month <= latest for month in best[: len(best) - required + 1]):
        result["reason"] = "not_near_application_date"
        side = "before" if best[0] < earliest else "after"
        result["detail"] = (
            f"the months start {best[0].strftime('%Y-%m')}, more than {near_months} month(s) "
            f"{side} the application date {application_date.isoformat()}"
            + ("; past months are history, not a projection" if side == "before" else "")
        )
    else:
        result["passed"] = True
        result["detail"] = (
            f"{len(best)} consecutive month(s), {best[0].strftime('%Y-%m')} to "
            f"{best[-1].strftime('%Y-%m')}"
        )
    return result


def check_expiry(expiry: date, today: date, valid_from: date | None = None) -> dict[str, Any]:
    if valid_from is not None and valid_from > today:
        return {
            "check": "not_expired",
            "passed": False,
            "reason": "not_yet_valid",
            "detail": f"valid from {valid_from.isoformat()}, after {today.isoformat()}",
        }
    if expiry < today:
        return {
            "check": "not_expired",
            "passed": False,
            "reason": "expired",
            "detail": f"expired {expiry.isoformat()}, {(today - expiry).days} day(s) ago",
        }
    days_left = (expiry - today).days
    detail = (
        f"expires today ({expiry.isoformat()})"
        if days_left == 0
        else f"expires {expiry.isoformat()}, in {days_left} day(s)"
    )
    return {"check": "not_expired", "passed": True, "reason": None, "detail": detail}


# --- command line -----------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Date checks for document validation")
    sub = parser.add_subparsers(dest="command", required=True)

    checks = sub.add_parser("time-checks")
    checks.add_argument("--time-model", required=True)

    dated = sub.add_parser("document-date")
    dated.add_argument("--date", required=True)
    dated.add_argument("--max-age-days", type=int, default=LETTER_MAX_AGE_DAYS)
    dated.add_argument("--today")

    recency = sub.add_parser("recency")
    recency.add_argument("--period-end", required=True)
    recency.add_argument("--max-age-days", type=int, default=STATEMENT_MAX_AGE_DAYS)
    recency.add_argument("--today")

    months = sub.add_parser("months")
    months.add_argument("--months", type=int, required=True)
    months.add_argument("--period", action="append", default=[])
    months.add_argument("--grace-days", type=int, default=MONTH_GRACE_DAYS)
    months.add_argument("--today")

    years = sub.add_parser("fiscal-years")
    years.add_argument("--year-end", action="append", default=[])
    years.add_argument("--years", type=int, default=2)
    years.add_argument("--fiscal-year-end", default="12-31")
    years.add_argument("--open-date")
    years.add_argument("--grace-days", type=int, default=YEAR_GRACE_DAYS)
    years.add_argument("--today")

    projection = sub.add_parser("projection")
    projection.add_argument("--range", dest="month_range")
    projection.add_argument("--month", action="append", default=[])
    projection.add_argument("--application-date")
    projection.add_argument("--required", type=int, default=PROJECTION_MONTHS)
    projection.add_argument("--near-months", type=int, default=PROJECTION_NEAR_MONTHS)
    projection.add_argument("--today")

    expiry = sub.add_parser("expiry")
    expiry.add_argument("--expiry-date", required=True)
    expiry.add_argument("--valid-from")
    expiry.add_argument("--today")
    return parser


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "time-checks":
            out: dict[str, Any] = {
                "time_model": args.time_model,
                "time_checks": time_checks_for(args.time_model),
            }
        else:
            today = parse_date("today", args.today) if args.today else date.today()
            if args.command == "document-date":
                out = check_recent(parse_date("date", args.date), today, args.max_age_days)
            elif args.command == "recency":
                out = check_recent(
                    parse_date("period-end", args.period_end),
                    today,
                    args.max_age_days,
                    "statement date",
                )
            elif args.command == "months":
                out = check_months(
                    [parse_period(value) for value in args.period],
                    args.months,
                    today,
                    args.grace_days,
                )
            elif args.command == "fiscal-years":
                out = check_fiscal_years(
                    [parse_date("year-end", value) for value in args.year_end],
                    today,
                    args.years,
                    parse_month_day(args.fiscal_year_end),
                    parse_date("open-date", args.open_date) if args.open_date else None,
                    args.grace_days,
                )
            elif args.command == "projection":
                shown = [parse_month(value) for value in args.month]
                if args.month_range:
                    shown += parse_month_range(args.month_range)
                application = (
                    parse_date("application-date", args.application_date)
                    if args.application_date
                    else today
                )
                out = check_projection(shown, application, args.required, args.near_months)
                out["application_date"] = application.isoformat()
            else:
                valid_from = parse_date("valid-from", args.valid_from) if args.valid_from else None
                out = check_expiry(parse_date("expiry-date", args.expiry_date), today, valid_from)
            out["today"] = today.isoformat()
    except DateInputError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
