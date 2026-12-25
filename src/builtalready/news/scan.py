"""`builtalready news [--days 7] [--json] [--output <file>]`: the weekly scan for what is new.

The feeds (`SOURCES`) are read concurrently and the repositories are merged (counted by
independent source). Live metrics come in batches through GraphQL (`github_batch.query`,
`CHUNK` repositories per request, so the REST core allowance is not used). Junk is rejected
(the reasons are counted, `rules.reason_of`) and what was shown before is skipped (a record in
the user cache; a broken record is ignored). Two outputs: new repositories that match a stored
`[[in_house]]` query of the registry ("an existing tool may be out now") and the best `FIRST`
overall. It does not ask a model; `--json` is for agents. Exit code: 0 complete, 3 incomplete
(a source or a metric failed), 1 no source could be read, 2 the output file cannot be written."""

import argparse
import functools
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from builtalready.core.parsing import Candidate, free_text, sanitize, sanitize_data
from builtalready.core.view.render import address_cell
from builtalready.infra import concurrency, disk_cache, errors, net, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.news import feeds, rules
from builtalready.sources import registry, remote_search
from builtalready.sources.github import github_batch

FIRST, SEEN_DAYS, OUTSIDE_MAX = 15, 365, 6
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
        except errors.ERRORS as error:
            result[name] = sanitize(errors.reason_of(error))[:120]
    return result


def measure(names: list[str]) -> dict[str, dict | None]:
    """GraphQL nodes (`github_batch.query`, `rules.BODY`): requested name (lower case) -> node, or
    None (not on GitHub). If a request fails, its names are missing (not measured)."""
    metric: dict[str, dict | None] = {}
    for i in range(0, len(names), CHUNK) if net.is_installed() else ():
        chunk = names[i : i + CHUNK]
        data = github_batch.graphql(github_batch.query(chunk, rules.BODY))
        metric |= {name.lower(): data[f"r{j}"] for j, name in enumerate(chunk) if f"r{j}" in data}
    return metric


def _candidates(
    read: dict[str, feeds.FeedResult | str], today: date
) -> tuple[list[Candidate], Counter, int]:
    """Candidates that were measured, merged (by new name) and not rejected; counts of the
    rejection reasons (also per source as `source:reason`); number of repositories that could not
    be measured."""
    listed: dict[str, dict[str, Any]] = {}
    for name, outcome in read.items():
        for full_name in outcome.repos if isinstance(outcome, feeds.FeedResult) else []:
            listed.setdefault(full_name.lower(), {"name": full_name, "sources": set()})[
                "sources"
            ].add(name)
    metric, combined, rejected = measure([repo["name"] for repo in listed.values()]), {}, Counter()
    for key, repo in listed.items():
        try:
            candidate = rules.candidate(node) if (node := metric.get(key)) else None
        except (ValueError, *errors.ERRORS):
            candidate = None
        if key in metric and candidate is None:
            rejected.update(
                ["not on GitHub", *(f"{source}:not on GitHub" for source in repo["sources"])]
            )
        if candidate is not None:
            merged = combined.setdefault(candidate["name"].lower(), candidate | {"sources": set()})
            merged["sources"] |= repo["sources"]
    remaining = []
    for candidate in combined.values():
        if reason := rules.reason_of(candidate, today):
            rejected.update([reason, *(f"{source}:{reason}" for source in candidate["sources"])])
        else:
            remaining.append(candidate | {"sources": sorted(candidate["sources"])})
    return remaining, rejected, sum(repo not in metric for repo in listed)


def scan(days: int, now: datetime) -> dict[str, Any]:
    """Full run: the result dictionary (ready for JSON). `remember` it once it was shown."""
    today, read = now.date(), _read(days, now)
    remaining, rejected, unmeasured = _candidates(read, today)
    seen, seen_note = read_seen()
    seen = _recent(seen, today)
    new = [candidate for candidate in remaining if candidate["name"].lower() not in seen]
    in_house = registry.load()["in_house"]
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
        "best": rules.rank_all(new, today)[:FIRST],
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


def _link(name: str, link: str) -> str:
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def _row(rank: int, candidate: Candidate) -> str:
    cells = [
        str(rank),
        _link(candidate["name"], candidate["url"]),
        free_text(candidate["description"][:90]),
        ", ".join(candidate["sources"]),
        str(candidate["stars"]),
        candidate["last_push"],
        free_text(candidate["license"]),
    ]
    return f"| {' | '.join(cells)} |"


def markdown(result: dict[str, Any]) -> str:
    """One-screen report: the source table, rejected, relevant to your own tools, best `FIRST`."""
    lines = [
        f"# What is new · {result['date']} (last {result['day']} days)",
        "",
        "| source | entries | repos | rejected | note |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {source['stated']} | {source['repo']} | {source['rejected']} | "
        f"{'failed: ' * source['failed']}{free_text(source['note'])} |"
        for name, source in result["sources"].items()
    ]
    rejected = " · ".join(
        f"{name} {count}"
        for name, count in sorted(result["rejected"].items(), key=lambda pair: -pair[1])
    )
    lines += [
        "",
        f"Rejected: {rejected or 'none'}; unmeasured {result['unmeasured']}; "
        f"shown before {result['previously_shown']}",
        "",
        "## Relevant to your own tools",
    ]
    lines += [
        f"- {_link(hit['name'], hit['url'])}: {free_text(hit['in_house'])} "
        f'(query "{free_text(hit["query"])}"); you built this yourself, '
        "an existing tool may be out now"
        for hit in result["relevant"]
    ] or ["- none"]
    lines += [
        "",
        f"## Best {FIRST}",
        "| # | repository | what | sources | stars | push | license |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [_row(rank, candidate) for rank, candidate in enumerate(result["best"], 1)]
    outside = [_link(tool["name"], tool["url"]) for tool in result["outside_github"][:OUTSIDE_MAX]]
    lines += [f"\nOutside GitHub (not measured): {' · '.join(outside)}"] if outside else []
    return "\n".join(lines + [f"\nNote: {free_text(note)}" for note in result["notes"]]) + "\n"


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
    text = json.dumps(result, ensure_ascii=False, indent=1) if args.json else markdown(result)
    _show(text, args.output)
    if note := remember(found):
        print(f"builtalready: seen items: {note}", file=sys.stderr)
    failed = [source for source in result["sources"].values() if source["failed"]]
    if len(failed) == len(SOURCES):
        sys.exit(1)
    if failed or result["unmeasured"]:
        sys.exit(3)
