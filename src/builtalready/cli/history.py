"""The local history: what was searched, what came first, and which tool was chosen.

It stays on this machine and answers the question that no exam answers: does a search lead to a
tool that is really used? `BUILTALREADY_HISTORY=/dev/null` turns it off."""

import json
import os
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from builtalready.core.candidate_rows import is_tool_name
from builtalready.core.result import Result
from builtalready.core.safe_text import sanitize, sanitize_data
from builtalready.infra import command_line, errors, jsonl, paths

RECENT = 200_000  # bytes at the end of the history, some hundred searches
TOP = 5  # names kept per search
SHOWN = 20  # searches printed


def _now() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")


def _is_off() -> bool:
    return paths.is_off(os.environ.get(paths.FILES["history"].variable, ""))


def _session() -> dict[str, str]:
    """The Claude Code session that runs this command (set in its tool calls), so that the
    plugin's reminder asks only that session (`cli.remind`)."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return {"session": session} if session else {}


def add_search(result: Result, deep: bool, seconds: float) -> None:
    """Append a finished search. A history that cannot be written does not disturb the search."""
    judge = result.get("judge") or {}
    record = {
        "time": _now(),
        "query": result["query"],
        "mode": "deep" if deep else "quick",
        "seconds": round(seconds),
        "verdict": judge.get("verdict"),
        "top": [candidate["name"] for candidate in result["candidates"][:TOP]],
        "incomplete": bool(result.get("incomplete_reasons")),
    } | _session()
    jsonl.append(paths.FILES["history"].path(), record)


def _recent_names() -> set[str]:
    """The first results of the last searches, in lower case; empty if there is no history."""
    try:
        records = jsonl.tail(paths.FILES["history"].path(), RECENT)
    except OSError:
        return set()
    return {str(name).lower() for record in records for name in record.get("top") or []}


def chose(argv: Sequence[str]) -> None:
    """`builtalready chose <name|none>`: note what was taken after the last searches."""
    parser = command_line.Parser(
        prog="builtalready chose",
        description="Note which tool you took (local; shows how often a search helps).",
    )
    parser.add_argument(
        "tool",
        help="the name as the result lists it (owner/name, or the package name if there is no "
        "repository), or `none` if you build the part yourself",
    )
    parser.add_argument("--for", dest="need", default="", help="the part of the project it is for")
    parser.add_argument("--why", default="", help="one sentence, above all for `none`")
    args = parser.parse_args(argv)
    if args.tool != "none" and not is_tool_name(args.tool):
        errors.stop(f"give owner/name, a package name or none, not: {sanitize(args.tool)}")
    if _is_off():
        print("builtalready: the history is off, so nothing was noted")
        return
    recent = _recent_names()
    record = {"time": _now(), "chose": args.tool, "for": args.need, "why": args.why} | _session()
    if error := jsonl.append(paths.FILES["history"].path(), record):
        errors.stop(f"could not write the history ({error})")
    known = args.tool == "none" or args.tool.lower() in recent
    note = "" if known else " (it was not among the first results of your recent searches)"
    print(f"builtalready: noted {sanitize(args.tool)}{note}")


def _is_record(record: dict[str, Any]) -> bool:
    """Tell whether this is a search or a choice as written here (the file may be edited)."""
    named = record.get("chose", record.get("query"))
    top = record.get("top") or []
    return (
        isinstance(record.get("time"), str)
        and isinstance(named, str)
        and isinstance(top, list)
        and all(isinstance(name, str) for name in top)
    )


def _found_ranks(records: list[dict[str, Any]]) -> list[int]:
    """For each chosen tool that an earlier search had found: its position (0 is first) in the
    latest such search."""
    ranks = []
    for position, record in enumerate(records):
        if record.get("chose", "none") == "none":
            continue
        for earlier in reversed(records[:position]):
            names = [name.lower() for name in earlier.get("top") or []]
            if record["chose"].lower() in names:
                ranks.append(names.index(record["chose"].lower()))
                break
    return ranks


def summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts over all records: searches, verdicts, choices, and where a chosen tool stood in the
    latest search that had found it (`found_first`, `found_top`)."""
    searches = [record for record in records if "query" in record]
    chosen = [record for record in records if "chose" in record]
    ranks = _found_ranks(records)
    return {
        "searches": len(searches),
        "deep": sum(record.get("mode") == "deep" for record in searches),
        "incomplete": sum(bool(record.get("incomplete")) for record in searches),
        "verdicts": dict(
            Counter(str(search["verdict"]) for search in searches if search.get("verdict"))
        ),
        "chosen": sum(record["chose"] != "none" for record in chosen),
        "built_own": sum(record["chose"] == "none" for record in chosen),
        "found_first": ranks.count(0),
        "found_top": len(ranks),
    }


def _line(record: dict[str, Any]) -> str:
    """One choice or search as a terminal line."""
    if "chose" in record:
        reason = " · ".join(part for part in (record.get("for"), record.get("why")) if part)
        text = f"  chose {record['chose']}" + (f" ({reason})" if reason else "")
    else:
        first = next(iter(record.get("top") or []), "nothing")
        text = f"{record['query']} → {first} ({record.get('verdict') or record.get('mode')})"
    return sanitize(f"{record['time'][:16].replace('T', ' ')} {text}")


def show(argv: Sequence[str]) -> None:
    """`builtalready history`: the last searches and choices, and the counts over all of them."""
    parser = command_line.Parser(
        prog="builtalready history", description="Show your searches and choices (local file)."
    )
    parser.add_argument("--json", action="store_true", help="every record and the counts")
    args = parser.parse_args(argv)
    records = list(filter(_is_record, jsonl.records(paths.FILES["history"].path())))
    counts = summary(records)
    if args.json:
        print(
            json.dumps(
                sanitize_data({"summary": counts, "records": records}), ensure_ascii=False, indent=1
            )
        )
        return
    if _is_off():
        print("builtalready: the history is off (BUILTALREADY_HISTORY)")
        return
    for record in records[-SHOWN:]:
        print(_line(record))
    verdicts = counts.pop("verdicts")
    shown = [f"{name.replace('_', ' ')}: {value}" for name, value in counts.items()]
    shown += [f"verdict {name}: {value}" for name, value in verdicts.items()]
    print(", ".join(shown))
