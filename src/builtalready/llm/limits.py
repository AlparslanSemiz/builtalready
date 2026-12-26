"""Usage limits of the model families: a family that hit its limit is marked full and skipped.

The marker is `{"end": <epoch>, "checked": <epoch>}` in `cache_dir()/family/<family>.json`. It is
read again on every check, so all runs share it. A marker that cannot be written stays in this
process (`FULL`), under the same rules.

1. Set (`reason_of`): a limit error marks the family until the end time in the message, or for
   `DEFAULT_S` if that time cannot be read (`reset_time`).
2. Probe (`claim`): providers sometimes lift a limit early. When the last check is `RECHECK_S` old,
   one call goes through. The check time is written before that call, so other threads and later
   runs do not probe too.
3. Result: an answer from the provider removes the marker (`lift`). A cached answer does not, but
   it uses up the probe. Another limit error sets a new marker. Any other failure keeps the old one
   until the next probe.

A marker without a check time (older versions) or with one in the future is probed at once. A broken
file is ignored. There is no lock between processes, on purpose: two runs can probe at the same
instant, which costs one extra failing call."""

import contextlib
import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from builtalready.infra import disk_cache, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.llm import routes
from builtalready.llm.failures import OFF_SCHEMA
from builtalready.llm.reset_time import MAX_S, parse_reset, quota_reset

DEFAULT_S = 15 * 60  # seconds: a limit whose end cannot be read
RECHECK_S = 3600  # seconds a marker is trusted before the family is probed again
LOCK = threading.RLock()  # `claim` reads and writes the marker in one step
STATUS = re.compile(r"(?:API Error|status|code)\D{0,10}([45]\d\d)\b", re.I)
LIMIT = re.compile(
    r"usage limit|hit your (?:usage )?limit|limit reached|rate.?limit|quota|too many requests", re.I
)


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
    # an answer came; the rest quotes the model, not the provider
    if message.startswith(OFF_SCHEMA):
        return OFF_SCHEMA
    full = bool(quota and (quota.get("percent") or 0) >= 100)  # Claude's quota event
    if not (full or LIMIT.search(message)):
        status = STATUS.search(message)
        return message.split(":", 1)[0][:80] + (f" (HTTP {status[1]})" if status else "")
    moment = now()
    local = datetime.fromtimestamp(moment, UTC).astimezone()  # times in the message are local
    end = parse_reset(message, local) or quota_reset(quota, local)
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
    others skip it for another `RECHECK_S`); give that marker to `lift` after an answer. A family
    whose traffic the user routes elsewhere is skipped too (`routes`)."""
    if note := routes.own_route(family):
        return note, None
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
