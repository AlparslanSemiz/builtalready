"""Scoring a run against the exam's gold queries (pure).

For each query: whether an accepted answer is in the top 10, its state (passed, missed,
unmeasured), which sources found it and which missed it. The run's decision looks only at core
queries."""

from collections.abc import Iterable
from typing import Any, NamedTuple

from builtalready.core.candidate_rows import Candidate
from builtalready.core.safe_text import cell, sanitize

STATE = {"passed": "passed", "missed": "✗ missed", "unmeasured": "? unmeasured"}
TITLE = "| query | top 10 | best answer | found by | missed by | unavailable |"
FAILED = "model unavailable: "  # how a result's `model` line starts if the model failed


class Outcome(NamedTuple):
    """How one gold query went."""

    state: str  # a key of `STATE`
    best_in_top3: bool
    row: list[str]  # its line in the report's table


def hit(
    candidates: list[Candidate], accepted: Iterable[str], first: int = 10
) -> tuple[int, Candidate] | None:
    """Return (rank, candidate) of the first accepted answer in the top `first`, or None."""
    accepted_names = {name.lower() for name in accepted}
    for rank, candidate in enumerate(candidates[:first], 1):
        if candidate["name"].lower() in accepted_names:
            return rank, candidate
    return None


def source_note(name: str) -> bool:
    """Tell whether an `unavailable` key names a whole source, which can make a result incomplete.

    The table and the exam share this rule: a source name has no "/" before any detail in
    parentheses. Notes about one candidate or side data do (`repos/…`, `ecosyste.ms/…`,
    `deps.dev/…`). Free text in parentheses, such as a model query, does not count."""
    return "/" not in name.split(" (", 1)[0]


def missing_sources(result: dict[str, Any]) -> list[str]:
    """Return the sources that could not be searched (see `source_note`); any makes a query
    unmeasured."""
    return [name for name in result["unavailable"] if source_note(name)]


def _source_name(label: str) -> str:
    return label.split(" (", 1)[0]


def evaluate(query: dict[str, Any], result: dict[str, Any]) -> Outcome:
    """Return a gold query's state, whether its best answer is in the top 3, and its table row.

    The state is `passed` if an accepted answer is in the top 10, even when a source was
    unavailable; otherwise `unmeasured` if any source was unavailable, else `missed`. A source
    found the answer if the answer is among its candidates at any rank. The first accepted name
    is the best answer."""
    accepted_names = {name.lower() for name in query["accepted"]}
    found_by = {
        _source_name(source)
        for candidate in result["candidates"]
        if candidate["name"].lower() in accepted_names
        for source in candidate["sources"]
    }
    first_hit = hit(result["candidates"], query["accepted"])
    state = "passed" if first_hit else ("unmeasured" if missing_sources(result) else "missed")
    names = [candidate["name"].lower() for candidate in result["candidates"]]
    best = query["accepted"][0].lower()
    rank = names.index(best) + 1 if best in names else None
    row = [
        query["text"],
        f"✓ {first_hit[0]}. {first_hit[1]['name']}" if first_hit else STATE[state],
        f"{rank}." if rank else "-",
        ", ".join(sorted(found_by)) or "-",
        ", ".join(name for name in result["sources_checked"] if name not in found_by) or "-",
        ", ".join(result["unavailable"]) or "-",
    ]
    return Outcome(state, bool(rank and rank <= 3), row)


def measurement_report(results: Iterable[tuple[dict[str, Any], dict[str, Any]]]) -> tuple[str, int]:
    """Build the Markdown report and the run's exit code from (gold query, result) pairs.

    Only core queries decide: PASSED (0) if all passed, FAILED (1) if any missed or there are
    none, UNMEASURED (2, run again) if none missed but some were unmeasured. Queries outside the
    core get their own section."""
    lines, decision = [], ("PASSED", 0)
    for title, core in (("Core", True), ("Outside the core (does not decide)", False)):
        group = [evaluate(query, result) for query, result in results if query["core"] is core]
        lines += _section(title, group)
        if core:
            decision = _decision(group)
            not_passed = [outcome.row[0] for outcome in group if outcome.state != "passed"]
            extra = f" (not passed: {sanitize('; '.join(not_passed))})" if not_passed else ""
            lines.insert(0, f"Decision: {decision[0]}{extra}\n")
    return "\n".join(lines).rstrip(), decision[1]


def _section(title: str, group: list[Outcome]) -> list[str]:
    """The report's heading with its counts and the table of one group of queries."""
    count = {state: sum(outcome.state == state for outcome in group) for state in STATE}
    summary = ", ".join(
        f"{n} {STATE[state]}" for state, n in count.items() if n and state != "passed"
    )
    top3 = sum(outcome.best_in_top3 for outcome in group)
    heading = (
        f"### {title}: top 10: {count['passed']}/{len(group)} · top 3 (best answer): "
        f"{top3}/{len(group)}" + (f" ({summary})" if summary else "")
    )
    rows = ["| " + " | ".join(cell(value) for value in outcome.row) + " |" for outcome in group]
    return [heading, "", TITLE, "|---|---|---|---|---|---|", *rows, ""]


def _decision(core: list[Outcome]) -> tuple[str, int]:
    """The run's decision and exit code from the core queries."""
    states = {outcome.state for outcome in core}
    if "missed" in states or not core:
        return "FAILED", 1
    return ("UNMEASURED", 2) if "unmeasured" in states else ("PASSED", 0)


def model_state(results: Iterable[dict[str, Any]]) -> tuple[int, list[str]]:
    """Count the sentences where the model was used and list why it failed in the others."""
    states = [str(result.get("model") or "") for result in results]
    used = sum(state.startswith("model (") for state in states)
    return used, [state.removeprefix(FAILED) for state in states if state.startswith(FAILED)]


def model_summary(results: Iterable[dict[str, Any]], model_on: bool) -> str:
    """Return the exam header line on the model: how many sentences used it, how many failed and
    why. If it was on but failed everywhere, say so, so a baseline result does not pass for one
    with the model."""
    if not model_on:
        return "Model: off"
    used, failed = model_state(results)
    reasons = f" ({sanitize('; '.join(sorted(set(failed))))[:200]})" if failed else ""
    if failed and not used:
        return f"Model: on BUT NEVER AVAILABLE, {len(failed)} sentences failed{reasons}"
    return f"Model: on; {used} sentences used it, {len(failed)} sentences failed{reasons}"
