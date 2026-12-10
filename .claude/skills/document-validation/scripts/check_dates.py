"""Date arithmetic for document validation: expiry, recency and period coverage.

Usage:
    python check_dates.py time-checks --time-model lifetime|expiring|periodic [--duration-given]
    python check_dates.py expiry --expiry-date D [--valid-from D] [--today D]
    python check_dates.py recency --period-end D [--max-age-days 45] [--today D]
    python check_dates.py coverage --months N --period START:END [--period START:END ...]
                                   [--max-age-days 45] [--today D]

Dates are YYYY-MM-DD. --today defaults to the current date and exists so a run can be repeated
for a fixed validation date. Output is one JSON object; exit code 0 when the check ran (passed or
not), 2 when the input is wrong.

Rules (plan section 1 and open decision 3):
- lifetime: no time check. expiring: not expired today. periodic: recent enough, and period
  coverage when a duration was given.
- A document is valid on its expiry date and invalid from the next day. A document whose
  valid-from date is after today is not yet valid.
- Coverage: N full consecutive calendar months, with no gap, ending no more than
  --max-age-days before today. Partial months do not count. Overlapping periods are fine, and a
  longer period (6 months for a request of 3) passes.

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from typing import Any

TIME_MODELS = ("lifetime", "expiring", "periodic")
DEFAULT_MAX_AGE_DAYS = 45
ONE_DAY = timedelta(days=1)

Period = tuple[date, date]


class DateInputError(ValueError):
    """Input the checks refuse (bad date, end before start, unknown time model)."""


def parse_date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise DateInputError(f"{name} must be a date as YYYY-MM-DD") from exc


def parse_period(value: str) -> Period:
    start_text, sep, end_text = value.partition(":")
    if not sep:
        raise DateInputError("a period is START:END, for example 2026-09-01:2026-09-30")
    start, end = parse_date("period start", start_text), parse_date("period end", end_text)
    if end < start:
        raise DateInputError("a period cannot end before it starts")
    return start, end


def time_checks_for(time_model: str, duration_given: bool = False) -> list[str]:
    """The time checks a document of this time model gets. The time model alone decides."""
    if time_model not in TIME_MODELS:
        raise DateInputError("time model must be lifetime, expiring or periodic")
    if time_model == "expiring":
        return ["not_expired"]
    if time_model == "periodic":
        return ["recent_enough", "period_covered"] if duration_given else ["recent_enough"]
    return []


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


def check_recency(
    period_end: date, today: date, max_age_days: int = DEFAULT_MAX_AGE_DAYS
) -> dict[str, Any]:
    if period_end > today:
        return {
            "check": "recent_enough",
            "passed": False,
            "reason": "period_in_future",
            "detail": f"period ends {period_end.isoformat()}, after {today.isoformat()}",
        }
    age = (today - period_end).days
    passed = age <= max_age_days
    return {
        "check": "recent_enough",
        "passed": passed,
        "reason": None if passed else "too_old",
        "detail": f"period ended {period_end.isoformat()}, {age} day(s) ago (limit {max_age_days})",
    }


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _month_end(day: date) -> date:
    return _next_month(_month_start(day)) - ONE_DAY


def _next_month(first: date) -> date:
    return date(first.year + 1, 1, 1) if first.month == 12 else date(first.year, first.month + 1, 1)


def _previous_month(first: date) -> date:
    return date(first.year - 1, 12, 1) if first.month == 1 else date(first.year, first.month - 1, 1)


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


def check_coverage(
    periods: list[Period],
    required_months: int,
    today: date,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> dict[str, Any]:
    """Do the periods together cover `required_months` full consecutive recent calendar months?

    The window is anchored on the latest full calendar month the periods cover. `covered_from`
    and `covered_to` are the run of full months actually covered, ending at that month. `gaps`
    lists what is missing from the required window.
    """
    if required_months < 1:
        raise DateInputError("months must be 1 or more")
    if not periods:
        raise DateInputError("give at least one period")
    result: dict[str, Any] = {
        "required_months": required_months,
        "covered_months": 0,
        "covered_from": None,
        "covered_to": None,
        "gaps": [],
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
    # The latest full calendar month that is covered: walk back from the month of the last day.
    month = _month_start(latest_end)
    earliest = _month_start(merged[0][0])
    anchor: date | None = None
    while month >= earliest:
        if _covered(merged, month, _month_end(month)):
            anchor = month
            break
        month = _previous_month(month)
    if anchor is None:
        result["reason"] = "no_full_month"
        result["detail"] = "the periods do not cover any full calendar month"
        return result

    covered_months = 0
    first = anchor
    month = anchor
    while _covered(merged, month, _month_end(month)):
        covered_months += 1
        first = month
        month = _previous_month(month)
    window_end = _month_end(anchor)
    window_start = anchor
    for _ in range(required_months - 1):
        window_start = _previous_month(window_start)

    age = (today - window_end).days
    result.update(
        covered_months=covered_months,
        covered_from=first.isoformat(),
        covered_to=window_end.isoformat(),
        gaps=_gaps(merged, window_start, window_end),
    )
    if covered_months < required_months:
        # A hole with coverage before it is a gap; otherwise the documents just start too late.
        earliest_day = merged[0][0].isoformat()
        internal = any(gap["from"] > earliest_day for gap in result["gaps"])
        result["reason"] = "gap" if internal else "too_short"
        result["detail"] = (
            f"{covered_months} full consecutive month(s) ending {window_end.isoformat()}, "
            f"{required_months} required"
        )
    elif age > max_age_days:
        result["reason"] = "too_old"
        result["detail"] = (
            f"coverage ends {window_end.isoformat()}, {age} day(s) ago (limit {max_age_days})"
        )
    else:
        result["passed"] = True
        result["detail"] = (
            f"{covered_months} full consecutive month(s), {first.isoformat()} to "
            f"{window_end.isoformat()}, ending {age} day(s) ago"
        )
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Date checks for document validation")
    sub = parser.add_subparsers(dest="command", required=True)

    checks = sub.add_parser("time-checks")
    checks.add_argument("--time-model", required=True)
    checks.add_argument("--duration-given", action="store_true")

    expiry = sub.add_parser("expiry")
    expiry.add_argument("--expiry-date", required=True)
    expiry.add_argument("--valid-from")
    expiry.add_argument("--today")

    recency = sub.add_parser("recency")
    recency.add_argument("--period-end", required=True)
    recency.add_argument("--max-age-days", type=int, default=DEFAULT_MAX_AGE_DAYS)
    recency.add_argument("--today")

    coverage = sub.add_parser("coverage")
    coverage.add_argument("--months", type=int, required=True)
    coverage.add_argument("--period", action="append", default=[])
    coverage.add_argument("--max-age-days", type=int, default=DEFAULT_MAX_AGE_DAYS)
    coverage.add_argument("--today")
    return parser


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "time-checks":
            out: dict[str, Any] = {
                "time_model": args.time_model,
                "time_checks": time_checks_for(args.time_model, args.duration_given),
            }
        else:
            today = parse_date("today", args.today) if args.today else date.today()
            if args.command == "expiry":
                valid_from = parse_date("valid-from", args.valid_from) if args.valid_from else None
                out = check_expiry(parse_date("expiry-date", args.expiry_date), today, valid_from)
            elif args.command == "recency":
                out = check_recency(
                    parse_date("period-end", args.period_end), today, args.max_age_days
                )
            else:
                out = check_coverage(
                    [parse_period(value) for value in args.period],
                    args.months,
                    today,
                    args.max_age_days,
                )
            out["today"] = today.isoformat()
    except DateInputError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
