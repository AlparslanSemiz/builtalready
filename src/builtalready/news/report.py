"""The one-screen Markdown report of the news scan (pure; `news.scan` builds the result)."""

from typing import Any

from builtalready.core.candidate import NewsCandidate
from builtalready.core.safe_text import free_text
from builtalready.core.view.render import address_cell

FIRST = 15  # repositories in the list
OUTSIDE_MAX = 6  # tools outside GitHub in the last line


def _link(name: str, link: str) -> str:
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def _row(rank: int, candidate: NewsCandidate) -> str:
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
    lines = [f"# What is new · {result['date']} (last {result['day']} days)", ""]
    lines += _source_lines(result["sources"])
    lines += _rejected_lines(result)
    lines += _relevant_lines(result["relevant"])
    lines += _best_lines(result["best"])
    outside = [_link(tool["name"], tool["url"]) for tool in result["outside_github"][:OUTSIDE_MAX]]
    lines += [f"\nOutside GitHub (not measured): {' · '.join(outside)}"] if outside else []
    lines += [f"\nNote: {free_text(note)}" for note in result["notes"]]
    return "\n".join(lines) + "\n"


def _source_lines(sources: dict[str, dict]) -> list[str]:
    lines = [
        "| source | entries | repos | rejected | note |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {source['stated']} | {source['repo']} | {source['rejected']} | "
        f"{'failed: ' * source['failed']}{free_text(source['note'])} |"
        for name, source in sources.items()
    ]
    return lines


def _rejected_lines(result: dict[str, Any]) -> list[str]:
    by_count = sorted(result["rejected"].items(), key=lambda pair: -pair[1])
    rejected = " · ".join(f"{name} {count}" for name, count in by_count)
    return [
        "",
        f"Rejected: {rejected or 'none'}; unmeasured {result['unmeasured']}; "
        f"shown before {result['previously_shown']}",
    ]


def _relevant_lines(relevant: list[dict[str, str]]) -> list[str]:
    lines = [
        f"- {_link(hit['name'], hit['url'])}: {free_text(hit['in_house'])} "
        f'(query "{free_text(hit["query"])}"); you built this yourself, '
        "an existing tool may be out now"
        for hit in relevant
    ]
    return ["", "## Relevant to your own tools", *(lines or ["- none"])]


def _best_lines(best: list[NewsCandidate]) -> list[str]:
    return [
        "",
        f"## Best {FIRST}",
        "| # | repository | what | sources | stars | push | license |",
        "|---|---|---|---|---|---|---|",
        *(_row(rank, candidate) for rank, candidate in enumerate(best, 1)),
    ]
