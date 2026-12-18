"""Opening-hours schedules with a fallback for legacy place rows."""

import re
from datetime import datetime, time, timedelta
from functools import lru_cache

import pandas as pd
from opening_hours import OpeningHours, ParserError, State

from .config import LATE_HOUR, TZ

# The parser's holiday database does not cover Cambodia. Keep these hours visible,
# but leave their status unknown, as with open-ended times and appointment rules.
UNCERTAIN_SCHEDULE = re.compile(r"\b(?:PH|SH)\b|\d\+")


@lru_cache(maxsize=4096)
def parse_schedule(value):
    if not value:
        return None
    try:
        return OpeningHours(value, timezone=TZ)
    except ParserError:
        return None


def hours_rule(row) -> str:
    value = row.get("opening_hours") if hasattr(row, "get") else getattr(row, "opening_hours", None)
    return value if isinstance(value, str) else ""


def legacy_hours(row):
    if hasattr(row, "get"):
        return row.get("open_hour"), row.get("close_hour")
    return getattr(row, "open_hour", None), getattr(row, "close_hour", None)


def has_hours(row) -> bool:
    rule = hours_rule(row)
    if rule:
        return parse_schedule(rule) is not None
    opening, closing = legacy_hours(row)
    return pd.notna(opening) and pd.notna(closing)


def is_open_at(open_h, close_h, hour) -> bool:
    if pd.isna(open_h) or pd.isna(close_h):
        return False
    open_h, close_h = float(open_h), float(close_h) % 24
    if open_h == close_h:
        return True
    if open_h < close_h:
        return open_h <= hour < close_h
    return hour >= open_h or hour < close_h


def closes_late(open_h, close_h) -> bool:
    return pd.notna(open_h) and pd.notna(close_h) and (close_h >= LATE_HOUR or close_h < open_h)


def open_status(row, now=None) -> bool | None:
    rule = hours_rule(row)
    local = now if isinstance(now, datetime) else datetime.now(TZ)
    if rule:
        schedule = parse_schedule(rule)
        if schedule is None or UNCERTAIN_SCHEDULE.search(rule):
            return None
        state, _ = schedule.state(local)
        return None if state == State.UNKNOWN else state == State.OPEN
    if not has_hours(row):
        return None
    hour = now if isinstance(now, (int, float)) else local.hour + local.minute / 60
    return is_open_at(*legacy_hours(row), hour)


def late_status(row, now: datetime) -> bool | None:
    rule = hours_rule(row)
    if not rule:
        return closes_late(*legacy_hours(row)) if has_hours(row) else None
    schedule = parse_schedule(rule)
    if schedule is None or UNCERTAIN_SCHEDULE.search(rule):
        return None
    start = datetime.combine(now.date(), time(LATE_HOUR), TZ) - timedelta(seconds=1)
    end = datetime.combine(now.date() + timedelta(days=1), time(), TZ)
    states = {state for _, _, state, _ in schedule.intervals(start, end)}
    if State.OPEN in states:
        return True
    return None if State.UNKNOWN in states else False
