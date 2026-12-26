"""When a usage limit ends: read the end time out of the provider's message.

Pure: no clock and no files, `now_` is given and has a time zone. Only a plausible end counts:
in the future and at most `MAX_S` away. `limits` keeps the markers."""

import math
import re
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_S = 7 * 24 * 3600  # seconds: no limit lasts longer
JUST_PAST = timedelta(minutes=5)  # a clock time this little ago is the limit's end, not tomorrow
# "try again at 4:17 PM", "resets 2:10pm (Europe/Istanbul)", "try again at Dec 17th, 2026 4:17 PM":
# an optional date (month, day, year), the hour and minute, am/pm, an IANA zone in brackets
CLOCK = re.compile(
    r"(?:try again at|resets?(?: at)?)\s+(?:(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})"
    r"(?:st|nd|rd|th)?,?\s+(?:(?P<year>\d{4}),?\s+)?(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?"
    r"\s*(?P<meridiem>[ap]\.?m\b\.?)?(?:\s*\((?P<zone>[\w/+-]+)\))?",
    re.I,
)
# "try again in 2 hours 5 minutes", "try again in 11.054s"
DURATION = re.compile(
    r"(?:try again|resets) in\s+(?P<duration>(?:\d+(?:\.\d+)?\s*[a-z]+[\s,]*(?:and\s+)?)+)", re.I
)
UNITS = {  # seconds: how the unit is written
    86400: "d day days",
    3600: "h hr hrs hour hours",
    60: "m min mins minute minutes",
    1: "s sec secs second seconds",
    0.001: "ms millisecond milliseconds",
}
UNIT_SECONDS = {name: seconds for seconds, names in UNITS.items() for name in names.split()}
MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTHS = {name: number for number, name in enumerate(MONTH_NAMES, 1)}
EPOCH = re.compile(r"limit reached\|(\d{10})")  # old Claude message: "…|<epoch>"


def parse_reset(message: str, now_: datetime) -> datetime | None:
    """End time in a limit message: "try again at 4:17 PM", "resets 2:10pm (Europe/Istanbul)",
    "try again at Dec 17th, 2026 4:17 PM", "try again in 2 hours 5 minutes", "…|<epoch>". Without
    a zone `now_`'s zone is used. None if it cannot be parsed or is implausible (past, beyond
    `MAX_S`)."""
    if stamp := EPOCH.search(message):
        return _plausible(datetime.fromtimestamp(int(stamp[1]), UTC), now_)
    if inside := DURATION.search(message):
        return _after(inside["duration"], now_)
    clock = CLOCK.search(message)
    return _plausible(_from_clock(clock, now_), now_) if clock else None


def quota_reset(quota: dict[str, Any] | None, now_: datetime) -> datetime | None:
    """Reset time (ISO) of Claude's `rate_limit_event`, if plausible."""
    try:
        end = datetime.fromisoformat(str((quota or {}).get("resets_at")))
    except ValueError:
        return None
    return _plausible(end, now_)


def _plausible(end: datetime | None, now_: datetime) -> datetime | None:
    """The end if it has a time zone, is in the future and at most `MAX_S` away, else None."""
    if end is None or end.tzinfo is None:
        return None
    return end if now_ < end <= now_ + timedelta(seconds=MAX_S) else None


def _after(duration: str, now_: datetime) -> datetime | None:
    """`now_` plus a duration such as "2 hours 5 minutes", in whole seconds; None if it adds up to
    nothing, is longer than `MAX_S` or has an unknown unit."""
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", duration.lower())
    if any(unit not in UNIT_SECONDS for _, unit in parts):
        return None
    seconds = math.ceil(sum(float(amount) * UNIT_SECONDS[unit] for amount, unit in parts))
    return now_ + timedelta(seconds=seconds) if 0 < seconds <= MAX_S else None


def _from_clock(clock: re.Match[str], now_: datetime) -> datetime | None:
    """The moment a `CLOCK` match names, in its zone: on its date if it has one, else the next
    time the clock shows it."""
    if (time_of_day := _time_of_day(clock)) is None:
        return None
    hour, minute = time_of_day
    local = now_.astimezone(_zone(clock["zone"]) or now_.tzinfo)
    if clock["month"]:
        return _on_date(clock, local, hour, minute)
    return _next_at(local, hour, minute)


def _time_of_day(clock: re.Match[str]) -> tuple[int, int] | None:
    """(hour 0-23, minute) of the match, or None if it is no valid time."""
    hour, minute = int(clock["hour"]), int(clock["minute"] or 0)
    meridiem = (clock["meridiem"] or "").lower()
    if not clock["minute"] and not meridiem:  # a bare number ("resets 2") is not a time
        return None
    if meridiem and not 1 <= hour <= 12:
        return None
    if hour > 23 or minute > 59:
        return None
    if meridiem:
        hour = hour % 12 + 12 * meridiem.startswith("p")
    return hour, minute


def _next_at(local: datetime, hour: int, minute: int) -> datetime:
    """The next moment the clock shows this time. A time up to `JUST_PAST` ago is the end that
    the provider named, read after it passed (the message names the minute, and the answer takes
    a while): the limit holds for one more minute. An older one means the next day."""
    today = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)  # "resets 11:58pm", read at 00:01
    if any(timedelta(0) <= local - moment < JUST_PAST for moment in (yesterday, today)):
        return local + timedelta(minutes=1)
    return today if today > local else today + timedelta(days=1)


def _on_date(clock: re.Match[str], local: datetime, hour: int, minute: int) -> datetime | None:
    """The time on the named date; without a year, the next such date. None if there is none."""
    if (month := MONTHS.get(clock["month"][:3].lower())) is None:
        return None
    try:
        year = int(clock["year"] or local.year)
        named = local.replace(year, month, int(clock["day"]), hour, minute, 0, 0)
        if clock["year"] or named > local:
            return named
        return named.replace(year=named.year + 1)
    except ValueError:  # no such day, or a Feb 29 that the next year has not
        return None


def _zone(name: str | None) -> tzinfo | None:
    """The IANA time zone named in the message, or None (then `now_`'s zone is used)."""
    try:
        return ZoneInfo(name) if name and "/" in name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None
