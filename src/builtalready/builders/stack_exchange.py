"""Downloads the questions of the Stack Exchange site `softwarerecs` into the hub index.

The plain text of the question title and body is the need text; the links in answers with a score of
at least 1 are the tools (`hub_text.question`).

It uses the official API 2.3 `/questions` without a key: 300 requests per day per IP, 100 questions
per page, answers in the same request. `FILTERS` (made with filters/create) asks for the bodies and
the answer scores and leaves out the owners and the last editor, so no user name or personal field
arrives. License CC BY-SA 4.0: the attribution is in the candidate label and in `hubs.toml`.

- Resumable: it goes up by creation date and keeps the last date in the `progress` table, so the
  same command continues where it stopped, and after the end takes the new questions.
- Once a month it scans again by last activity date, for old questions that got an answer later
  (`ACTIVE_INTERVAL`, `ACTIVE_MAX`).
- Polite: at most `DAILY_MAX` requests per day (counted in the file before the request), it obeys
  the `backoff` field, and it stops when fewer than `QUOTA_LEFT_MIN` requests are left."""

import dataclasses
import sqlite3
import time
import urllib.parse
from datetime import UTC, datetime
from typing import Any

from builtalready.core.texts import hub_text
from builtalready.infra.net import Unavailable, fetch, read_json
from builtalready.sources.local import hub_index

ROOT = "https://api.stackexchange.com/2.3/questions"
SITE = "softwarerecs"  # its name in the API
HUB = "softwarerecs.stackexchange.com"  # its name in the hub record
# Adds question.body, answers and answer.body/score; removes owner and editor.
FILTERS = "!FuhdUmAz2O0QhWsN-hULrqFBHu"
DAILY_MAX = 280  # requests per day (the site allows 300)
QUOTA_LEFT_MIN = 10  # requests; with fewer left the download stops
PAGE = 100  # questions per request
ACTIVE_INTERVAL = 30 * 86_400  # seconds the activity cursor may lag
ACTIVE_MAX = 20  # requests per run for the scan by activity
RANK = {"last": ("creation", "creation_date"), "active": ("activity", "last_activity_date")}
BODY_MAX = 16 << 20  # bytes of a page
INTERVAL = 0.5  # seconds between requests, at least
sleep = time.sleep  # tests replace it with a fake


def _read(db: sqlite3.Connection, key: str, default: str = "") -> str:
    row = db.execute("SELECT value FROM progress WHERE key = ?", (key,)).fetchone()
    return str(row[0]) if row else default


def _write(db: sqlite3.Connection, **values: object) -> None:
    db.executemany(
        "INSERT OR REPLACE INTO progress VALUES (?, ?)",
        [(f"stack_{name}", str(value)) for name, value in values.items()],
    )


def address(last: int, rank: str = "creation") -> str:
    """Return the address of the page that starts at the date `last`, ordered by `rank`.

    `rank` is the creation or the activity date, ascending. `last` is included: a question of
    the same second is written again, which makes no duplicate."""
    query = {
        "site": SITE,
        "sort": rank,
        "order": "asc",
        "min": last,
        "pagesize": PAGE,
        "filter": FILTERS,
    }
    return f"{ROOT}?{urllib.parse.urlencode(query)}"


def write_page(db: sqlite3.Connection, data: dict[str, Any], hub: hub_index.Hub, field: str) -> int:
    """Write the questions of a page to the index, one part per question.

    A question that is written again is refreshed in place; one that gives no row (an address
    that is not https) is left out and keeps what it had. Return the largest value of `field`
    (creation or last activity date). If none of several questions gives a row, the answer has
    another form than expected (a renamed field): `Unavailable` and nothing is written, so that
    the download never moves past questions that it did not store. A single question that
    cannot be read does not stop it: the same page would come again with every run."""
    questions = data.get("items")
    if not isinstance(questions, list):
        raise Unavailable("unexpected response format: no list `items`")
    parts = [
        (question["question_id"], question[field], hub_text.question(question))
        for question in questions
        if isinstance(question, dict)
        and isinstance(question.get("question_id"), int)
        and isinstance(question.get(field), int)
    ]
    readable = [(identity, rows) for identity, _, rows in parts if rows]
    if len(questions) > 1 and not readable:
        raise Unavailable(f"none of the {len(questions)} questions of a page could be read")
    for identity, rows in readable:
        hub_index.write(db, f"stack:{identity}", hub, rows)
    return max((day for _, day, _ in parts), default=0)


@dataclasses.dataclass
class Quota:
    """Request state of a run.

    It has today's counter (kept in the file), the requests of this run and their limit (per scan),
    the wait, and the remaining quota."""

    day: str
    counter: int
    limit: int = 0
    request: int = 0
    wait: float = 0.0
    remaining: object = None

    def has_room(self) -> bool:
        """Tell whether the limits and the remaining quota allow one more request."""
        low = isinstance(self.remaining, int) and self.remaining < QUOTA_LEFT_MIN
        return self.request < self.limit and self.counter < DAILY_MAX and not low


def _scan(db: sqlite3.Connection, hub: hub_index.Hub, cursor: str, quota: Quota) -> None:
    """Read page by page from the date of `cursor` (a key of `RANK`: creation or activity).

    It goes on while `quota` allows, commits after each page and stops at the end."""
    rank, field = RANK[cursor]
    last = int(_read(db, f"stack_{cursor}", "0"))
    while quota.has_room():
        sleep(max(quota.wait, INTERVAL))
        quota.request += 1
        quota.counter += 1
        _write(db, day=quota.day, counter=quota.counter)  # a failed request still counts
        db.commit()
        data = read_json(fetch(address(last, rank), None, BODY_MAX))
        last = max(last, write_page(db, data, hub, field))
        _write(db, **{cursor: last})
        db.commit()
        quota.remaining = data.get("quota_remaining")
        quota.wait = float(data.get("backoff") or 0)
        if not data.get("has_more"):
            break  # the end: the next run continues from this date


def download(
    db: sqlite3.Connection, max_requests: int, hub: hub_index.Hub, now: int | None = None
) -> str:
    """Send at most `max_requests` requests and return a summary.

    Today's counter counts too: the total stays at most `DAILY_MAX`.

    If the activity cursor is older than `ACTIVE_INTERVAL`, it scans again first (at most
    `ACTIVE_MAX` requests), then takes the new questions. The first run sets the cursor to now:
    what it downloads is current. While no question is stored, it starts at the first one,
    whatever the saved date says."""
    now = now or int(time.time())
    today = datetime.now(UTC).date().isoformat()
    quota = Quota(
        today, int(_read(db, "stack_counter", "0")) if _read(db, "stack_day") == today else 0
    )
    if not db.execute("SELECT 1 FROM section WHERE hub = ? LIMIT 1", (hub.name,)).fetchone():
        # 0.2.0 to 0.7.2 moved the date on without storing a question: start again (asked
        # before the activity scan, which stores questions of its own)
        _write(db, last=0)
    if not (active := int(_read(db, "stack_active", "0"))):
        _write(db, active=now)
    elif now - active >= ACTIVE_INTERVAL:
        quota.limit = min(max_requests, ACTIVE_MAX)
        _scan(db, hub, "active", quota)
    quota.limit = max_requests
    _scan(db, hub, "last", quota)
    db.commit()
    question_count = db.execute("SELECT count(*) FROM done WHERE part LIKE 'stack:%'").fetchone()[0]
    remaining = quota.remaining if quota.remaining is not None else "?"
    return (
        f"Stack Exchange: this run {quota.request} requests "
        f"(today {quota.counter}/{DAILY_MAX}, remaining quota {remaining}); "
        f"{question_count} questions in the index"
    )
