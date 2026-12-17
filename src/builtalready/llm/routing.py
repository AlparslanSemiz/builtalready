"""Model family choice, in one place: step (suggestion, web, judge) → families in order.

If a family does not answer (usage limit, time box, no sandbox, broken answer), the same prompt
goes once to the other (`attempt`). A family that hit its usage limit is marked full, in the
process and on disk (`cache_dir()/family/<family>.json`), until the end time in the message, or
for `DEFAULT_S` if that cannot be parsed (`reason_of`); later calls skip it. A broken marker file
is ignored. In deep web search both families run at once (`paired`): when one passes `LATENESS` s
and the other is ready, the late one's process group is stopped and a note says so. Which family
answered each step, and why others failed, goes to `result["models"]` (`record`).
"""

import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, wait
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from builtalready.infra import concurrency, disk_cache, errors, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.infra.process import cancel, cancellable
from builtalready.llm import gemini_cli

FAMILIES = ("codex", "claude")  # order for the suggestion and the quick web search
RESERVE = "gemini"  # suggestions only, when both families fail (why: `gemini_cli`)
OPPOSITE = {"codex": "claude", "claude": "codex"}
JUDGE = ("claude", "codex")  # judge order when both families searched
DEFAULT_S, MAX_S, LATENESS = 15 * 60, 7 * 24 * 3600, 150
TEMP = "called a tool"  # a passing error: the same prompt usually works the second time
FULL: dict[str, float] = {}  # family → end of the limit (epoch s), in this process
LOCK = threading.Lock()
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


def in_order(step: str, searcher: Iterable[str] = ()) -> tuple[str, ...]:
    """The step's families in order: Codex then Claude for suggestion and web (then the reserve
    for the suggestion, if it is installed); for the judge the searcher's opposite first, then the
    `JUDGE` order."""
    reserve = os.environ.get("BUILTALREADY_RESERVE") != "0" and gemini_cli.is_installed()
    if step == "suggestion" and reserve:
        return (*FAMILIES, RESERVE)
    if step != "judge":
        return FAMILIES
    searcher = set(searcher)
    opposites = [
        OPPOSITE[family]
        for family in sorted(searcher)
        if family in OPPOSITE and OPPOSITE[family] not in searcher
    ]
    return tuple(dict.fromkeys([*opposites, *JUDGE]))


def who(step: str) -> tuple[list[str], str]:
    """The families that a step can ask now, and a line that also names those at their limit."""
    notes = {family: limit_note(family) for family in in_order(step)}
    free = [family for family, note in notes.items() if note is None]
    full = [f"{family}: {note}" for family, note in notes.items() if note]
    return free, "; ".join([", then ".join(free) or "no model is free", *full])


def attempt[T](
    families: Sequence[str], invoke: Callable[[str], T], error_type: type[Exception]
) -> tuple[T, str, list[str]]:
    """Try the families in order, skipping full ones. If all fail and the last failure is a
    passing one (`TEMP`: the model tried to call a tool, the answer was dropped), that family
    gets one more try. Return (answer, family, "family: reason" notes); raise `error_type` with all
    reasons if it still fails."""
    failed: list[str] = []

    def one(family: str) -> T | None:
        try:
            return invoke(family)
        except error_type as error:
            failed.append(f"{family}: {error}")
            return None

    for family in families:
        if (note := limit_note(family)) is not None:
            failed.append(f"{family}: {note}")
        elif (answer := one(family)) is not None:
            return answer, family, failed
    last = next((name for name in reversed(families) if limit_note(name) is None), None)
    own = next((note for note in reversed(failed) if note.startswith(f"{last}: ")), "")
    if last and TEMP in own and (answer := one(last)) is not None:
        return answer, last, failed
    raise error_type("; ".join(failed) or "no family")


def paired[T](
    families: Sequence[str], invoke: Callable[[str], T], error_type: type[Exception]
) -> tuple[dict[str, T], list[str]]:
    """Run the families at once (full ones skipped): the answers and the failure notes, in
    family order. All are awaited, but after `LATENESS` s with an answer ready, the process
    groups of the unfinished ones are stopped (`cancel`) and noted as dropped."""
    failed = {family: note for family in families if (note := limit_note(family)) is not None}
    working = [family for family in families if family not in failed]
    tokens = {family: threading.Event() for family in working}
    ready: dict[str, T] = {}
    with concurrency.pool(len(working)) as pool:
        futures = {
            pool.submit(_with_token, tokens[family], invoke, family): family for family in working
        }
        for call in _wait(set(futures), ready, time.monotonic() + LATENESS):
            try:
                ready[futures[call]] = call.result()
            except (error_type, *errors.INTERNAL_ERRORS) as error:
                failed[futures[call]] = (
                    str(error) if isinstance(error, error_type) else errors.reason_of(error)
                )
        for call, family in futures.items():
            if not call.done() or (family not in ready and family not in failed):
                cancel(tokens[family])
                failed[family] = f"{LATENESS} s was not enough, dropped"
    return ready, [f"{family}: {failed[family]}" for family in families if family in failed]


def _wait[T](pending: set[Future[T]], ready: dict[str, T], deadline: float) -> Iterator[Future[T]]:
    """Yield calls as they finish; stop waiting after `deadline` once an answer is `ready`."""
    while pending and not (ready and deadline <= time.monotonic()):
        seconds = max(0.0, deadline - time.monotonic()) if ready else None
        finished_jobs, pending = wait(pending, timeout=seconds, return_when=FIRST_COMPLETED)
        yield from finished_jobs


def _with_token[T](token: threading.Event, invoke: Callable[[str], T], family: str) -> T:
    with cancellable(token):
        return invoke(family)


def reason_of(family: str, message: str, quota: dict[str, Any] | None = None) -> str:
    """Short note for a failed call (only its class and HTTP status, e.g. "claude 1 (HTTP 529)",
    never the raw message).
    On a usage limit the family is marked full until the end, and the note gives the end."""
    full = bool(quota and (quota.get("percent") or 0) >= 100)  # Claude's quota event
    if not (full or LIMIT.search(message)):
        status = STATUS.search(message)
        return message.split(":", 1)[0][:80] + (f" (HTTP {status[1]})" if status else "")
    now = datetime.now(UTC).astimezone()  # times in the message are local
    end = parse_reset(message, now) or _quota_reset(quota, now)
    end_epoch = (end or now + timedelta(seconds=DEFAULT_S)).timestamp()
    with LOCK:
        FULL[family] = end_epoch
    disk_cache.write(_path(family), json.dumps({"end": end_epoch}))
    return _text(end_epoch)


def limit_note(family: str) -> str | None:
    """The limit note if the family is full now (process marker, else disk), or None."""
    now = time.time()
    with LOCK:
        end = FULL.get(family)
    if end is None or end <= now:
        end = _from_disk(family, now)
    return _text(end) if end is not None and now < end else None


def _from_disk(family: str, now: float) -> float | None:
    """End time from the disk marker if valid and not expired; a broken file is deleted."""

    def valid(text: str) -> bool:
        try:
            data = read_json(text)
        except Unavailable:
            return False
        return isinstance(data, dict) and type(data.get("end")) in (int, float)

    record = disk_cache.read(_path(family), MAX_S, valid)
    end = None if record is None else float(read_json(record[0])["end"])
    if end is None or not now < end <= now + MAX_S:
        return None
    with LOCK:
        FULL[family] = end
    return end


def _path(family: str) -> Path:
    return paths.cache_dir() / "family" / f"{family}.json"


def _text(end: float) -> str:
    local = datetime.fromtimestamp(end, UTC).astimezone()
    return f"usage limit reached (until {local:%d.%m %H:%M})"


def _quota_reset(quota: dict[str, Any] | None, now: datetime) -> datetime | None:
    """Reset time (ISO) of Claude's `rate_limit_event`, if plausible."""
    try:
        end = datetime.fromisoformat(str((quota or {}).get("resets_at")))
    except ValueError:
        return None
    return _plausible(end, now)


def _plausible(end: datetime | None, now: datetime) -> datetime | None:
    """The end if it has a time zone, is in the future and at most `MAX_S` away, else None."""
    if end is None or end.tzinfo is None:
        return None
    return end if now < end <= now + timedelta(seconds=MAX_S) else None


def parse_reset(message: str, now: datetime) -> datetime | None:
    """End time in a limit message (pure; `now` has a time zone): "try again at 4:17 PM",
    "resets 2:10pm (Europe/Istanbul)", "try again at Dec 17th, 2026 4:17 PM", "try again in
    2 hours 5 minutes", "…|<epoch>". Without a zone `now`'s zone is used; a past time means the
    next day. None if it cannot be parsed or is implausible (past, beyond `MAX_S`)."""
    if stamp := STAMP.search(message):
        return _plausible(datetime.fromtimestamp(int(stamp[1]), UTC), now)
    if inside := INSIDE.search(message):
        chunks = re.findall(r"(\d+)\s*([a-z])", inside["duration"], re.I)
        seconds = sum(int(amount) * UNIT.get(unit.lower(), 0) for amount, unit in chunks)
        return _plausible(now + timedelta(seconds=seconds), now) if seconds else None
    clock = HOUR.search(message)
    return _plausible(_from_clock(clock, now), now) if clock else None


def _from_clock(clock: re.Match[str], now: datetime) -> datetime | None:
    hour, minute, meridiem = (
        int(clock["hour"]),
        int(clock["minute"] or 0),
        (clock["meridiem"] or "").lower(),
    )
    invalid = (not clock["minute"] and not meridiem) or (meridiem and not 1 <= hour <= 12)
    if invalid or hour > 23 or minute > 59:  # a bare number ("resets 2") is not a time
        return None
    hour = hour % 12 + 12 * meridiem.startswith("p") if meridiem else hour
    local = now.astimezone(_zone(clock["zone"]) or now.tzinfo)
    if not clock["month"]:
        candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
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
    """The IANA time zone named in the message, or None (then `now`'s zone is used)."""
    try:
        return ZoneInfo(name) if name and "/" in name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def record(result: dict[str, Any], step: str, family: str, failed: Sequence[str] = ()) -> None:
    """Write the step's answering family (or "-") and the failure notes to `result["models"]`."""
    models = result.setdefault("models", {})
    models[step] = family or "-"
    if failed:
        models.setdefault("failed", {})[step] = "; ".join(failed)
