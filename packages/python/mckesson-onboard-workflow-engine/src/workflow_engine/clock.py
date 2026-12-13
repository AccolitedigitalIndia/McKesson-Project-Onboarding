"""Time arithmetic for timers: an interval, and "due after" in wall or business time.

Pure: the start is always passed in, nothing here reads the clock.

An interval is what the database prints for an ``interval`` column: ``10 days``,
``1 day 6 hours``, ``00:30:00``, ``1 day 02:00:00``. Months and years are refused: they have no
fixed length.

**Wall time** adds the interval as it is (a day is 24 hours).

**Business time** (a calendar is given) counts only working time:

* whole **days** are working days: the same time of day on the next working day (a weekend or a
  holiday is skipped), moved into the working hours if it falls outside them;
* **hours, minutes and seconds** are working time: the hours of an open period, nothing while the
  calendar is closed.

So ``10 days`` from Monday 09:00 is the second Monday after, 09:00; ``2 hours`` from 16:00 on a
day that closes at 17:00 is 09:00 the next working day (one hour left, then one hour). How long a
business day is, is not given by the calendar: it is open question 2 of the SLA proposal. A target
written in days is a number of working days whatever the opening hours are.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from workflow_engine.snapshot.models import Calendar

_PART = re.compile(r"(\d+)\s*(days?|hours?|hrs?|minutes?|mins?|seconds?|secs?)\b", re.I)
_CLOCK = re.compile(r"(?<![\d:])(\d+):(\d{2})(?::(\d{2}))?(?![\d:])")
# commas and the word "and" between the parts of an interval
_SEPARATORS = re.compile(r"\s*,\s*|\s+and\s+", re.I)
_UNIT_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


class IntervalError(ValueError):
    """The text is not an interval this library reads, or the calendar has no working time."""


def parse_interval(text: str) -> timedelta:
    """``'1 day 16 hours'`` as a timedelta. Raises IntervalError for anything else."""
    rest = text.strip()
    if not rest:
        raise IntervalError("an empty interval")
    rest = _SEPARATORS.sub(" ", rest)  # "1 day, 6 hours" and "1 day and 6 hours"
    total = 0
    for m in _PART.finditer(rest):
        total += int(m.group(1)) * _UNIT_SECONDS[m.group(2)[0].lower()]
    rest = _PART.sub(" ", rest)
    for m in _CLOCK.finditer(rest):
        total += int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
    rest = _CLOCK.sub(" ", rest)
    if rest.strip():
        raise IntervalError(f"cannot read the interval {text!r}")
    return timedelta(seconds=total)


class _Periods:
    """The open periods of each date of one calendar, as local times."""

    def __init__(self, calendar: Calendar) -> None:
        self.tz = ZoneInfo(calendar.time_zone)
        self._weekly: dict[int, list[tuple[time, time]]] = {}
        for p in calendar.working_periods:
            self._weekly.setdefault(p.weekday, []).append(
                (time.fromisoformat(p.opens), time.fromisoformat(p.closes))
            )
        for periods in self._weekly.values():
            periods.sort()
        self._holidays = {h.date: h for h in calendar.holidays}
        if not self._weekly:
            raise IntervalError(f"calendar {calendar.calendar!r} has no working period")

    def on(self, day: date) -> list[tuple[time, time]]:
        holiday = self._holidays.get(day.isoformat())
        if holiday is not None:
            if holiday.opens is None or holiday.closes is None:
                return []
            return [(time.fromisoformat(holiday.opens), time.fromisoformat(holiday.closes))]
        return self._weekly.get(day.isoweekday(), [])

    def at(self, day: date, at: time) -> datetime:
        return datetime.combine(day, at, tzinfo=self.tz)

    def next_open(self, local: datetime) -> datetime:
        """``local`` if the calendar is open then, else the next time it opens."""
        day = local.date()
        for _ in range(3660):  # ten years with no open day means the calendar is wrong
            for opens, closes in self.on(day):
                if local < self.at(day, closes):
                    return max(local, self.at(day, opens))
            day += timedelta(days=1)
            local = self.at(day, time.min)
        raise IntervalError("no working time found in ten years")

    def next_working_day(self, day: date) -> date:
        for _ in range(3660):
            day += timedelta(days=1)
            if self.on(day):
                return day
        raise IntervalError("no working day found in ten years")


def add_working_time(start: datetime, delta: timedelta, calendar: Calendar) -> datetime:
    """``start`` plus ``delta`` of working time on ``calendar`` (see the module text)."""
    if start.tzinfo is None:
        raise ValueError("start must have a time zone")
    periods = _Periods(calendar)
    local = periods.next_open(start.astimezone(periods.tz))
    days = delta.days
    for _ in range(days):
        day = periods.next_working_day(local.date())
        local = periods.next_open(periods.at(day, local.time()))
    left = delta - timedelta(days=days)
    while left > timedelta(0):
        local = periods.next_open(local)
        closes = next(
            periods.at(local.date(), c) for _, c in periods.on(local.date()) if local.time() < c
        )
        # the arithmetic is in UTC: adding to a local time of a zone adds wall-clock time, which
        # is an hour out across a clock change
        room = closes.astimezone(UTC) - local.astimezone(UTC)
        if left <= room:
            local = (local.astimezone(UTC) + left).astimezone(periods.tz)
            left = timedelta(0)
        else:
            left -= room
            local = closes
    return local.astimezone(UTC)


def due_at(start: datetime, after: str, calendar: Calendar | None) -> datetime:
    """When something that begins at ``start`` and is due ``after`` that interval falls due."""
    delta = parse_interval(after)
    if calendar is None:
        if start.tzinfo is None:
            return start + delta
        return (start.astimezone(UTC) + delta).astimezone(start.tzinfo)
    return add_working_time(start, delta, calendar)


def find_calendar(calendars: Sequence[Calendar], name: str | None) -> Calendar | None:
    """The named calendar of the snapshot; None for no name (wall-clock time)."""
    if name is None:
        return None
    for cal in calendars:
        if cal.calendar == name:
            return cal
    raise KeyError(f"calendar {name!r} is not in the snapshot")
