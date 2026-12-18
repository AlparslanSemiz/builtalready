"""When an agent is reminded to note its choice, and what it is told. Pure: the caller reads the
history, the reminder state and the clock (`cli.remind`)."""

import json
from datetime import datetime, timedelta
from typing import Any

from builtalready.core.parsing import sanitize

# A search older than this is left alone: the hook runs at the end of every turn, so a search
# that got no reminder within two hours belongs to a session that was resumed or broke off.
WINDOW = timedelta(hours=2)
SHOWN, QUERY_MAX = 3, 120  # searches named in the message; characters per search
MENTION = 40  # characters of a query that must appear in a subagent's own transcript


def key(search: dict[str, Any]) -> str:
    """What the reminder state keeps per search: its time and query."""
    return f"{search.get('time')} {search.get('query')}"


def _age(search: dict[str, Any], now: datetime) -> timedelta | None:
    try:
        made = datetime.fromisoformat(str(search.get("time")))
    except ValueError:
        return None
    return now - made if made.tzinfo else None


def due(
    records: list[dict[str, Any]], reminded: set[str], session: str, now: datetime
) -> list[dict[str, Any]]:
    """The searches of `session` that need a reminder: made in the last `WINDOW`, after the
    session's last choice, and not reminded yet. Records of other sessions do not count."""
    mine = [record for record in records if record.get("session") == session]
    last_choice = max((i for i, record in enumerate(mine) if "chose" in record), default=-1)
    return [
        search
        for search in mine[last_choice + 1 :]
        if isinstance(search.get("query"), str)
        and key(search) not in reminded
        and (age := _age(search, now)) is not None
        and timedelta(0) <= age <= WINDOW
    ]


def mentions(transcript: str, search: dict[str, Any]) -> bool:
    """Whether a transcript (JSON lines) contains the start of the search's query, as a command
    or an MCP call writes it."""
    return json.dumps(search["query"][:MENTION], ensure_ascii=False)[1:-1] in transcript


def message(searches: list[dict[str, Any]]) -> str:
    """The text the agent gets. The queries are data that a person typed: cut and cleaned."""
    named = "; ".join(f'"{sanitize(s["query"])[:QUERY_MAX]}"' for s in searches[:SHOWN])
    more = f" and {len(searches) - SHOWN} more" if len(searches) > SHOWN else ""
    return (
        f"builtalready: this session searched for {named}{more}, and no choice is noted yet. "
        "If you have decided, note it before you finish, with the repository you really took: "
        '`builtalready chose <owner/name> --for "<part>"`, or `builtalready chose none --for '
        '"<part>" --why "<reason>"` if you write the part yourself. If nothing is decided yet, '
        "just finish. This reminder comes once per search."
    )
