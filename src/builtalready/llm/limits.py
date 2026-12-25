"""Usage limits of the model families: a family that hit its limit is marked full.

The marker (`{"end": <epoch>, "checked": <epoch>}`) is on disk (`cache_dir()/family/<family>.json`)
and is read again on every check, so all runs share it; only a marker that could not be written
stays in the process (`FULL`), under the same rules. It holds until the end time in the message,
or for `DEFAULT_S` if that cannot be parsed (`reason_of`). Providers sometimes lift a limit early,
so a marker is trusted only for `RECHECK_S` after it was last checked: then the next call that
would skip the family claims the probe (`claim`; the check time is set first, so the other
threads of the run wait for the next hour, and so do runs that read the marker later) and goes
through. Its answer from the provider removes the marker it claimed (`lift`; a cached answer
does not, but uses up the probe); the limit again marks it again; another failure keeps it until
the next probe. A marker without a check time (older versions) or with one in the future is due
at once; a broken marker file is ignored. There is no lock between processes, on purpose: two
runs that check at the same instant can both probe, which costs one extra failing call. `now` is
the clock.
"""

import contextlib
import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from builtalready.infra import disk_cache, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.llm.codex_cli import OFF_SCHEMA

DEFAULT_S, MAX_S, RECHECK_S = 15 * 60, 7 * 24 * 3600, 3600
JUST_PAST = timedelta(minutes=5)  # a clock time this little ago is the limit's end, not tomorrow
LOCK = threading.RLock()  # `claim` reads and writes the marker in one step
STATUS = re.compile(r"(?:API Error|status|code)\D{0,10}([45]\d\d)\b", re.I)
LIMIT = re.compile(
    r"usage limit|hit your (?:usage )?limit|limit reached|rate.?limit|quota|too many requests", re.I
)
HOUR = re.compile(
    r"(?:try again at|resets?(?: at)?)\s+(?:(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})"
    r"(?:st|nd|rd|th)?,?\s+(?:(?P<year>\d{4}),?\s+)?(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?"
    r"\s*(?P<meridiem>[ap]\.?m\b\.?)?(?:\s*\((?P<zone>[\w/+-]+)\))?",
    re.I,
)
INSIDE = re.compile(
    r"(?:try again|resets) in\s+(?P<duration>(?:\d+\s*[a-z]+[\s,]*(?:and\s+)?)+)", re.I
)
UNIT = {"d": 86400, "h": 3600, "m": 60, "s": 1}
MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTHS = {name: i for i, name in enumerate(MONTH_NAMES, 1)}
STAMP = re.compile(r"limit reached\|(\d{10})")  # old Claude message: "…|<epoch>"


class Marker(NamedTuple):
    """End of the limit and time of the last check (epoch s)."""

    end: float
    checked: float


FULL: dict[str, Marker] = {}  # family → marker that could not be written to disk


def now() -> float:
    """The clock of the markers (epoch s); tests replace it."""
    return time.time()


def reason_of(family: str, message: str, quota: dict[str, Any] | None = None) -> str:
    """Short note for a failed call (only its class and HTTP status, e.g. "claude 1 (HTTP 529)",
    never the raw message).
    On a usage limit the family is marked full until the end, and the note gives the end."""
    if message.startswith(
        OFF_SCHEMA
    ):  # an answer came; the rest quotes the model, not the provider
        return OFF_SCHEMA
    full = bool(quota and (quota.get("percent") or 0) >= 100)  # Claude's quota event
    if not (full or LIMIT.search(message)):
        status = STATUS.search(message)
        return message.split(":", 1)[0][:80] + (f" (HTTP {status[1]})" if status else "")
    moment = now()
    local = datetime.fromtimestamp(moment, UTC).astimezone()  # times in the message are local
    end = parse_reset(message, local) or _quota_reset(quota, local)
    marker = Marker((end or local + timedelta(seconds=DEFAULT_S)).timestamp(), moment)
    _store(family, marker)
    return _text(marker.end)


def is_skipped(family: str) -> bool:
    """Whether calls skip the family now: full and not due for its check."""
    marker = current(family)
    return marker is not None and not _is_due(marker)


def limit_note(family: str) -> str | None:
    """What to show while the family is full (also when its check is due), or None. Reading
    only: a due probe is not claimed (`claim` does that)."""
    if (marker := current(family)) is None:
        return None
    return _text(marker.end) + (", the next call checks again" if _is_due(marker) else "")


def claim(family: str) -> tuple[str | None, Marker | None]:
    """Before a call: (note, None) if the call must skip the family; (None, None) if it is
    free; (None, marker) if this call takes the family's probe (the check time is set now, so
    others skip it for another `RECHECK_S`); give that marker to `lift` after an answer."""
    with LOCK:
        if (marker := current(family)) is None:
            return None, None
        if not _is_due(marker):
            return _text(marker.end), None
        claimed = marker._replace(checked=now())
        _store(family, claimed)
        return None, claimed


def lift(family: str, claimed: Marker) -> None:
    """The family answered its probe: remove the marker if it is still the claimed one (a
    fresh limit hit meanwhile has a later check time, maybe the same end, and stays)."""
    with LOCK:
        if current(family) != claimed:
            return
        FULL.pop(family, None)
        with contextlib.suppress(OSError):
            _path(family).unlink(missing_ok=True)


def current(family: str) -> Marker | None:
    """The family's live marker: the one kept in the process (not writable), else the disk."""
    with LOCK:
        if (marker := FULL.get(family)) is not None and now() < marker.end:
            return marker
        FULL.pop(family, None)
        return _from_disk(family)


def _is_due(marker: Marker) -> bool:
    """Checked `RECHECK_S` ago or more, or in the future (a broken file, a clock set back)."""
    return not 0 <= now() - marker.checked < RECHECK_S


def _store(family: str, marker: Marker) -> None:
    """Write the marker to disk; keep it in the process only if that fails."""
    with LOCK:
        if disk_cache.write(_path(family), json.dumps(marker._asdict())):
            FULL[family] = marker
        else:
            FULL.pop(family, None)


def _from_disk(family: str) -> Marker | None:
    """The disk marker if valid and not expired (no check time: 0); a broken file is deleted."""

    def valid(text: str) -> bool:
        try:
            data = read_json(text)
        except Unavailable:
            return False
        return isinstance(data, dict) and type(data.get("end")) in (int, float)

    record = disk_cache.read(_path(family), MAX_S, valid)
    if record is None:
        return None
    data, moment = read_json(record[0]), now()
    checked = data.get("checked")
    marker = Marker(float(data["end"]), float(checked) if type(checked) in (int, float) else 0.0)
    return marker if moment < marker.end <= moment + MAX_S else None


def _path(family: str) -> Path:
    return paths.cache_dir() / "family" / f"{family}.json"


def _text(end: float) -> str:
    local = datetime.fromtimestamp(end, UTC).astimezone()
    return f"usage limit reached (until {local:%d.%m %H:%M})"


def _quota_reset(quota: dict[str, Any] | None, now_: datetime) -> datetime | None:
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


def parse_reset(message: str, now_: datetime) -> datetime | None:
    """End time in a limit message (pure; `now_` has a time zone): "try again at 4:17 PM",
    "resets 2:10pm (Europe/Istanbul)", "try again at Dec 17th, 2026 4:17 PM", "try again in
    2 hours 5 minutes", "…|<epoch>". Without a zone `now_`'s zone is used. A clock time up to
    `JUST_PAST` ago is the end that the provider named, read after it passed (the message names
    the minute, and the answer takes a while): the limit holds for one more minute. An older
    clock time means the next day. None if it cannot be parsed or is implausible (past, beyond
    `MAX_S`)."""
    if stamp := STAMP.search(message):
        return _plausible(datetime.fromtimestamp(int(stamp[1]), UTC), now_)
    if inside := INSIDE.search(message):
        chunks = re.findall(r"(\d+)\s*([a-z])", inside["duration"], re.I)
        seconds = sum(int(amount) * UNIT.get(unit.lower(), 0) for amount, unit in chunks)
        return _plausible(now_ + timedelta(seconds=seconds), now_) if seconds else None
    clock = HOUR.search(message)
    return _plausible(_from_clock(clock, now_), now_) if clock else None


def _from_clock(clock: re.Match[str], now_: datetime) -> datetime | None:
    hour, minute, meridiem = (
        int(clock["hour"]),
        int(clock["minute"] or 0),
        (clock["meridiem"] or "").lower(),
    )
    invalid = (not clock["minute"] and not meridiem) or (meridiem and not 1 <= hour <= 12)
    if invalid or hour > 23 or minute > 59:  # a bare number ("resets 2") is not a time
        return None
    hour = hour % 12 + 12 * meridiem.startswith("p") if meridiem else hour
    local = now_.astimezone(_zone(clock["zone"]) or now_.tzinfo)
    if not clock["month"]:
        candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if timedelta(0) <= local - candidate < JUST_PAST:  # the answer came late: ends now
            return local + timedelta(minutes=1)
        return candidate if candidate > local else candidate + timedelta(days=1)
    if (month := MONTHS.get(clock["month"][:3].lower())) is None:
        return None
    try:
        year = int(clock["year"] or local.year)
        candidate = local.replace(year, month, int(clock["day"]), hour, minute, 0, 0)
    except ValueError:
        return None
    return (
        candidate
        if clock["year"] or candidate > local
        else candidate.replace(year=candidate.year + 1)
    )


def _zone(name: str | None) -> tzinfo | None:
    """The IANA time zone named in the message, or None (then `now_`'s zone is used)."""
    try:
        return ZoneInfo(name) if name and "/" in name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None
