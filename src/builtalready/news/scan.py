"""`builtalready news [--days 7] [--json] [--output <file>]`: the weekly scan for what is new.

The feeds (`SOURCES`) are read concurrently and the repositories are merged (counted by
independent source). Live metrics come in batches through GraphQL (`github_batch.query`,
`CHUNK` repositories per request, so the REST core allowance is not used). Junk is rejected
(the reasons are counted, `rules.reason_of`) and what was shown before is skipped (a record in
the user cache; a broken record is ignored). Two outputs: new repositories that match a stored
`[[in_house]]` query of the registry ("an existing tool may be out now") and the best `FIRST`
overall. It does not ask a model; `--json` is for agents. Exit code: 0 complete, 3 incomplete
(a source or a metric failed), 1 no source could be read."""

import argparse
import functools
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from builtalready.core.parsing import Candidate, sanitize, sanitize_data
from builtalready.core.render import address_cell, free_text
from builtalready.infra import concurrency, disk_cache, errors, net, paths
from builtalready.infra.net import Unavailable, read_json
from builtalready.news import feeds, rules
from builtalready.sources import github_batch, registry, remote_search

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
        return {str(k): str(v)[:10] for k, v in data.items()}, ""
    except (Unavailable, KeyError, TypeError, AttributeError):
        return {}, "the record of seen items is broken, ignored"


def _read(day: int, now: datetime) -> dict[str, feeds.FeedResult | str]:
    """Read the sources concurrently; a source that fails leaves its error text."""
    jobs = [functools.partial(f, day, now) for f in SOURCES.values()]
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
    source: dict[str, dict[str, Any]] = {}
    for name, o in read.items():
        for d in o.repos if isinstance(o, feeds.FeedResult) else []:
            source.setdefault(d.lower(), {"name": d, "sources": set()})["sources"].add(name)
    metric, combined, rejected = measure([k["name"] for k in source.values()]), {}, Counter()
    for key, k in source.items():
        try:
            a = rules.candidate(node) if (node := metric.get(key)) else None
        except (ValueError, *errors.ERRORS):
            a = None
        if key in metric and a is None:
            rejected.update(["not on GitHub", *(f"{s}:not on GitHub" for s in k["sources"])])
        if a is not None:
            existing = combined.setdefault(a["name"].lower(), a | {"sources": set()})
            existing["sources"] |= k["sources"]
    remaining = []
    for a in combined.values():
        if reason := rules.reason_of(a, today):
            rejected.update([reason, *(f"{s}:{reason}" for s in a["sources"])])
        else:
            remaining.append(a | {"sources": sorted(a["sources"])})
    return remaining, rejected, sum(k not in metric for k in source)


def scan(day: int, now: datetime) -> dict[str, Any]:
    """Full run: the result dictionary (ready for JSON); what is shown goes to the seen record."""
    today, read = now.date(), _read(day, now)
    remaining, rejected, unmeasured = _candidates(read, today)
    seen, remark = read_seen()
    limit = (today - timedelta(days=SEEN_DAYS)).isoformat()  # older entries are forgotten
    seen = {k: v for k, v in seen.items() if v >= limit}
    new = [a for a in remaining if a["name"].lower() not in seen]
    in_house = registry.load()["in_house"]
    relevance = rules.relevant_to(new, in_house, remote_search.dictionary())
    best = rules.rank_all(new, today)[:FIRST]
    shown = {a["name"].lower() for a in best} | {i["name"].lower() for i in relevance}
    seen |= dict.fromkeys(shown, today.isoformat())
    write_note = disk_cache.write(seen_path(), json.dumps({"seen": seen}, sort_keys=True))
    outside = [d for o in read.values() if isinstance(o, feeds.FeedResult) for d in o.outside]
    return {
        "date": today.isoformat(),
        "day": day,
        "sources": _source_summary(read, rejected),
        "rejected": {k: v for k, v in rejected.items() if ":" not in k},
        "unmeasured": unmeasured,
        "previously_shown": len(remaining) - len(new),
        "relevant": relevance,
        "best": best,
        "outside_github": outside,
        "notes": [n for n in (remark, write_note) if n],
    }


def _source_summary(read: dict[str, feeds.FeedResult | str], rejected: Counter) -> dict[str, dict]:
    summary = {}
    for name, o in read.items():
        if isinstance(o, str):
            summary[name] = {"stated": 0, "repo": 0, "rejected": 0, "failed": True, "note": o}
            continue
        count = sum(v for k, v in rejected.items() if k.startswith(f"{name}:"))
        outside = f"outside GitHub {len(o.outside)}" if o.outside else ""
        note = "; ".join(n for n in (o.remark, outside) if n)
        summary[name] = {
            "stated": o.given,
            "repo": len(o.repos),
            "rejected": count,
            "failed": False,
            "note": note,
        }
    return summary


def _link(name: str, link: str) -> str:
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def _row(n: int, a: Candidate) -> str:
    cells = [
        str(n),
        _link(a["name"], a["url"]),
        free_text(a["description"][:90]),
        ", ".join(a["sources"]),
        str(a["stars"]),
        a["last_push"],
        free_text(a["license"]),
    ]
    return f"| {' | '.join(cells)} |"


def markdown(s: dict[str, Any]) -> str:
    """One-screen report: the source table, rejected, relevant to your own tools, best `FIRST`."""
    lines = [
        f"# What is new · {s['date']} (last {s['day']} days)",
        "",
        "| source | entries | repos | rejected | note |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {k} | {o['stated']} | {o['repo']} | {o['rejected']} | "
        f"{'failed: ' * o['failed']}{free_text(o['note'])} |"
        for k, o in s["sources"].items()
    ]
    rejected = " · ".join(f"{k} {v}" for k, v in sorted(s["rejected"].items(), key=lambda x: -x[1]))
    lines += [
        "",
        f"Rejected: {rejected or 'none'}; unmeasured {s['unmeasured']}; "
        f"shown before {s['previously_shown']}",
        "",
        "## Relevant to your own tools",
    ]
    lines += [
        f"- {_link(i['name'], i['url'])}: {free_text(i['in_house'])} "
        f'(query "{free_text(i["query"])}"); you built this yourself, '
        "an existing tool may be out now"
        for i in s["relevant"]
    ] or ["- none"]
    lines += [
        "",
        f"## Best {FIRST}",
        "| # | repository | what | sources | stars | push | license |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [_row(n, a) for n, a in enumerate(s["best"], 1)]
    outside = [_link(d["name"], d["url"]) for d in s["outside_github"][:OUTSIDE_MAX]]
    lines += [f"\nOutside GitHub (not measured): {' · '.join(outside)}"] if outside else []
    return "\n".join(lines + [f"\nNote: {free_text(n)}" for n in s["notes"]]) + "\n"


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
    arg = parser.parse_args(argv)
    result = sanitize_data(scan(arg.days, datetime.now(UTC)))
    text = json.dumps(result, ensure_ascii=False, indent=1) if arg.json else markdown(result)
    if arg.output:
        arg.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    failed = [o for o in result["sources"].values() if o["failed"]]
    if len(failed) == len(SOURCES):
        sys.exit(1)
    if failed or result["unmeasured"]:
        sys.exit(3)
