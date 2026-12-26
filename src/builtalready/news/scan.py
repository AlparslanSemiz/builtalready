"""The weekly scan for what is new: `builtalready news [--days 7] [--json] [--output <file>]`.

1. The feeds (`SOURCES`) are read concurrently and the repositories merged, counted by independent
   source.
2. Live metrics come in batches through GraphQL (`github_batch.query`), so the REST core allowance
   is not used.
3. Junk is rejected (`rules.reason_of`; the reasons are counted), and what was shown before is
   skipped (a record in the user cache; a broken one is ignored).
4. Two outputs: new repositories that match a stored `[[in_house]]` query of the registry ("an
   existing tool may be out now"), and the best `report.FIRST` overall.

It asks no model; `--json` is for agents. Exit code: 0 complete, 3 incomplete (a source or a metric
failed), 1 no source could be read, 2 the output file cannot be written."""

import argparse
import functools
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from builtalready.core.candidate import NewsCandidate, NewsRepository
from builtalready.core.safe_text import sanitize, sanitize_data
from builtalready.infra import concurrency, disk_cache, errors, net, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.news import feeds, report, rules
from builtalready.sources import own_registry, remote_search
from builtalready.sources.github import github_batch

SEEN_DAYS = 365
CHUNK = 20  # repositories per GraphQL request (a request with 50 got a 502 from GitHub)
SOURCES = {
    "trending": feeds.trending,
    "show-hn": feeds.hn,
    "console.dev": feeds.console,
    "selfh.st": feeds.selfhst,
    "this-week-in-rust": feeds.twir,
    "fresh-catalog": feeds.fresh,
}


def seen_path() -> Path:
    """Record of what was shown (user cache): `owner/name` (lower case) -> day of first display."""
    return paths.cache_dir() / "news" / "seen.json"


def read_seen() -> tuple[dict[str, str], str]:
    """The record and a note: no file gives an empty record; a broken file is ignored (note)."""
    if (record := disk_cache.read(seen_path(), None)) is None:
        return {}, ""
    try:
        data = read_json(record[0])["seen"]
        return {str(name): str(day)[:10] for name, day in data.items()}, ""
    except (Unavailable, KeyError, TypeError, AttributeError):
        return {}, "the record of seen items is broken, ignored"


def _read(days: int, now: datetime) -> dict[str, feeds.FeedResult | str]:
    """Read the sources concurrently; a source that fails leaves its error text."""
    jobs = [functools.partial(feed, days, now) for feed in SOURCES.values()]
    result: dict[str, feeds.FeedResult | str] = {}
    for name, future in zip(SOURCES, concurrency.run_concurrently(jobs), strict=True):
        try:
            result[name] = future.result()
        except net.NotApplicable as error:  # nothing failed: there is nothing to read here
            result[name] = feeds.FeedResult(0, [], [], f"not applicable: {sanitize(str(error))}")
        except errors.ERRORS as error:
            result[name] = sanitize(errors.reason_of(error))[:120]
    return result


def measure(names: list[str]) -> dict[str, dict | None]:
    """GraphQL nodes (`github_batch.query`, `rules.BODY`): requested name (lower case) -> node, or
    None (not on GitHub). A name that could not be read is missing (not measured)."""
    metric: dict[str, dict | None] = {}
    if not net.is_installed():
        return metric
    for i in range(0, len(names), CHUNK):
        chunk = names[i : i + CHUNK]
        answer = github_batch.answer(github_batch.query(chunk, rules.BODY))
        nodes = github_batch.nodes(answer, chunk)
        metric |= {name.lower(): node for name, node in nodes.items()}
    return metric


def _candidates(
    read: dict[str, feeds.FeedResult | str], today: date
) -> tuple[list[NewsCandidate], Counter, int]:
    """Candidates that were measured, merged (by new name) and not rejected; counts of the
    rejection reasons (also per source as `source:reason`); number of repositories that could not
    be measured."""
    listed = _listed(read)
    metric = measure([repo["name"] for repo in listed.values()])
    rejected: Counter[str] = Counter()
    merged, named_by = _merged(listed, metric, rejected)
    remaining = _accepted(merged, named_by, today, rejected)
    return remaining, rejected, sum(repo not in metric for repo in listed)


def _listed(read: dict[str, feeds.FeedResult | str]) -> dict[str, dict[str, Any]]:
    """Repositories of all sources: name (lower case) -> first spelling and the sources."""
    listed: dict[str, dict[str, Any]] = {}
    for source, outcome in read.items():
        if not isinstance(outcome, feeds.FeedResult):
            continue
        for full_name in outcome.repos:
            repo = listed.setdefault(full_name.lower(), {"name": full_name, "sources": set()})
            repo["sources"].add(source)
    return listed


def _merged(
    listed: dict[str, dict[str, Any]], metric: dict[str, dict | None], rejected: Counter
) -> tuple[dict[str, NewsRepository], dict[str, set[str]]]:
    """Candidates of the measured repositories, by their current name: two listed names of a
    renamed repository become one, and the second result holds the sources that named each. A
    repository that GitHub does not have counts as rejected."""
    merged: dict[str, NewsRepository] = {}
    named_by: dict[str, set[str]] = {}
    for key, repo in listed.items():
        try:
            candidate = rules.candidate(node) if (node := metric.get(key)) else None
        except (ValueError, *errors.ERRORS):
            candidate = None
        if candidate is not None:
            merged.setdefault(candidate["name"].lower(), candidate)
            named_by.setdefault(candidate["name"].lower(), set()).update(repo["sources"])
        elif key in metric:
            _reject(rejected, "not on GitHub", repo["sources"])
    return merged, named_by


def _accepted(
    merged: dict[str, NewsRepository],
    named_by: dict[str, set[str]],
    today: date,
    rejected: Counter,
) -> list[NewsCandidate]:
    remaining = []
    for key, candidate in merged.items():
        if reason := rules.reason_of(candidate, today):
            _reject(rejected, reason, named_by[key])
        else:
            remaining.append({**candidate, "sources": sorted(named_by[key])})
    return remaining


def _reject(rejected: Counter, reason: str, sources: set[str]) -> None:
    rejected.update([reason, *(f"{source}:{reason}" for source in sources)])


def scan(days: int, now: datetime) -> dict[str, Any]:
    """Full run: the result dictionary (ready for JSON). `remember` it once it was shown."""
    today, read = now.date(), _read(days, now)
    remaining, rejected, unmeasured = _candidates(read, today)
    seen, seen_note = read_seen()
    seen = _recent(seen, today)
    new = [candidate for candidate in remaining if candidate["name"].lower() not in seen]
    in_house = own_registry.load()["in_house"]
    relevance = rules.relevant_to(new, in_house, remote_search.dictionary())
    outside = [
        tool
        for outcome in read.values()
        if isinstance(outcome, feeds.FeedResult)
        for tool in outcome.outside
    ]
    return {
        "date": today.isoformat(),
        "day": days,
        "sources": _source_summary(read, rejected),
        "rejected": {key: value for key, value in rejected.items() if ":" not in key},
        "unmeasured": unmeasured,
        "previously_shown": len(remaining) - len(new),
        "relevant": relevance,
        "best": rules.rank_all(new, today)[: report.FIRST],
        "outside_github": outside,
        "notes": [seen_note] if seen_note else [],
    }


def _recent(seen: dict[str, str], today: date) -> dict[str, str]:
    """The entries of the last `SEEN_DAYS` days; older ones are forgotten."""
    limit = (today - timedelta(days=SEEN_DAYS)).isoformat()
    return {key: value for key, value in seen.items() if value >= limit}


def remember(result: dict[str, Any]) -> str:
    """Add the tools of a result to the seen record. Call it after the output was written: a tool
    that nobody saw must come again. Returns a note if the record cannot be written."""
    seen = _recent(read_seen()[0], date.fromisoformat(result["date"]))
    shown = {tool["name"].lower() for tool in (*result["best"], *result["relevant"])}
    seen |= dict.fromkeys(shown, result["date"])
    return disk_cache.write(seen_path(), json.dumps({"seen": seen}, sort_keys=True))


def _source_summary(read: dict[str, feeds.FeedResult | str], rejected: Counter) -> dict[str, dict]:
    summary = {}
    for name, outcome in read.items():
        if isinstance(outcome, str):
            summary[name] = {"stated": 0, "repo": 0, "rejected": 0, "failed": True, "note": outcome}
            continue
        count = sum(n for reason, n in rejected.items() if reason.startswith(f"{name}:"))
        outside = f"outside GitHub {len(outcome.outside)}" if outcome.outside else ""
        note = "; ".join(part for part in (outcome.note, outside) if part)
        summary[name] = {
            "stated": outcome.given,
            "repo": len(outcome.repos),
            "rejected": count,
            "failed": False,
            "note": note,
        }
    return summary


def _show(text: str, output: Path | None) -> None:
    """Write to the file, or to standard output; a file that cannot be written ends the run."""
    if output is None:
        sys.stdout.write(text)
        sys.stdout.flush()  # a closed pipe fails here, before the tools count as shown
        return
    try:
        output.write_text(text, encoding="utf-8")
    except OSError as error:
        errors.stop(f"cannot write {output}: {error.strerror}")


def main(argv: list[str] | None = None) -> None:
    """Command line; the output goes to stdout or to the file of `--output`."""
    parser = argparse.ArgumentParser(
        prog="builtalready news", description="Weekly scan for new tools."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        choices=range(1, 31),
        metavar="1-30",
        help="window: the last N days (default 7)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--output", type=Path, help="write the output to this file")
    args = parser.parse_args(argv)
    if args.output and not args.output.parent.is_dir():  # said before the scan, not after it
        errors.stop(f"cannot write {args.output}: no folder {args.output.parent}")
    found = scan(args.days, datetime.now(UTC))
    result = sanitize_data(found)
    text = (
        json.dumps(result, ensure_ascii=False, indent=1) if args.json else report.markdown(result)
    )
    _show(text, args.output)
    if note := remember(found):
        print(f"builtalready: seen items: {note}", file=sys.stderr)
    failed = [source for source in result["sources"].values() if source["failed"]]
    if len(failed) == len(SOURCES):
        sys.exit(1)
    if failed or result["unmeasured"]:
        sys.exit(3)
