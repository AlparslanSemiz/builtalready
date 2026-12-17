"""Scoring a run against the exam's gold queries (pure).

For each query: whether an accepted answer is in the top 10, its state (passed, missed,
unmeasured), which sources found it and which missed it. The run's decision looks only at core
queries."""

from collections.abc import Iterable
from typing import Any

from builtalready.core.parsing import Candidate, cell, sanitize


def hit(
    candidates: list[Candidate], accepted: Iterable[str], first: int = 10
) -> tuple[int, Candidate] | None:
    """Return (rank, candidate) of the first accepted answer in the top `first`, or None."""
    accepted_names = {k.lower() for k in accepted}
    for rank, a in enumerate(candidates[:first], 1):
        if a["name"].lower() in accepted_names:
            return rank, a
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
    return [k for k in result["unavailable"] if source_note(k)]


def _source_name(label: str) -> str:
    return label.split(" (", 1)[0]


def evaluate(query: dict[str, Any], result: dict[str, Any]) -> tuple[str, bool, list[str]]:
    """Return a gold query's state, whether its best answer is in the top 3, and its table row.

    The state is `passed` if an accepted answer is in the top 10, even when a source was
    unavailable; otherwise `unmeasured` if any source was unavailable, else `missed`. A source
    found the answer if the answer is among its candidates at any rank. The first accepted name
    is the best answer."""
    accepted_names = {k.lower() for k in query["accepted"]}
    finder = {
        _source_name(e)
        for a in result["candidates"]
        if a["name"].lower() in accepted_names
        for e in a["sources"]
    }
    holder = hit(result["candidates"], query["accepted"])
    state = "passed" if holder else ("unmeasured" if missing_sources(result) else "missed")
    names = [a["name"].lower() for a in result["candidates"]]
    best = query["accepted"][0].lower()
    rank = names.index(best) + 1 if best in names else None
    return (
        state,
        bool(rank and rank <= 3),
        [
            query["text"],
            f"✓ {holder[0]}. {holder[1]['name']}" if holder else STATE[state],
            f"{rank}." if rank else "-",
            ", ".join(sorted(finder)) or "-",
            ", ".join(k for k in result["sources_checked"] if k not in finder) or "-",
            ", ".join(result["unavailable"]) or "-",
        ],
    )


def measurement_report(results: Iterable[tuple[dict[str, Any], dict[str, Any]]]) -> tuple[str, int]:
    """Build the Markdown report and the run's exit code from (gold query, result) pairs.

    Only core queries decide: PASSED (0) if all passed, FAILED (1) if any missed or there are
    none, UNMEASURED (2, run again) if none missed but some were unmeasured. Queries outside the
    core get their own section."""
    text, decision = [], ("PASSED", 0)
    for title, core in (("Core", True), ("Outside the core (does not decide)", False)):
        group = [evaluate(s, r) for s, r in results if s["core"] is core]
        count = {d: sum(g[0] == d for g in group) for d in STATE}
        summary = ", ".join(f"{n} {STATE[d]}" for d, n in count.items() if n and d != "passed")
        top3 = sum(g[1] for g in group)
        text += [
            f"### {title}: top 10: {count['passed']}/{len(group)} · top 3 (best answer): "
            f"{top3}/{len(group)}" + (f" ({summary})" if summary else "")
        ]
        text += ["", TITLE, "|---|---|---|---|---|---|"]
        text += ["| " + " | ".join(cell(h) for h in g[2]) + " |" for g in group]
        text.append("")
        if core:
            missed = [g[2][0] for g in group if g[0] != "passed"]
            if count["missed"] or not group:
                decision = ("FAILED", 1)
            elif count["unmeasured"]:
                decision = ("UNMEASURED", 2)
            extra = f" (not passed: {sanitize('; '.join(missed))})" if missed else ""
            text.insert(0, f"Decision: {decision[0]}{extra}\n")
    return "\n".join(text).rstrip(), decision[1]


STATE = {"passed": "passed", "missed": "✗ missed", "unmeasured": "? unmeasured"}
TITLE = "| query | top 10 | best answer | found by | missed by | unavailable |"


FAILED = "model unavailable: "


def model_state(results: Iterable[dict[str, Any]]) -> tuple[int, list[str]]:
    """Count the sentences where the model was used and list why it failed in the others."""
    states = [str(s.get("model") or "") for s in results]
    used = sum(d.startswith("model (") for d in states)
    return used, [d.removeprefix(FAILED) for d in states if d.startswith(FAILED)]


def model_summary(results: Iterable[dict[str, Any]], is_open: bool) -> str:
    """Return the exam header line on the model: how many sentences used it, how many failed and
    why. If it was on but failed everywhere, say so, so a baseline result does not pass for one
    with the model."""
    if not is_open:
        return "Model: off (--no-model)"
    used, failed = model_state(results)
    reasons = f" ({sanitize('; '.join(sorted(set(failed))))[:200]})" if failed else ""
    if failed and not used:
        return f"Model: on BUT NEVER AVAILABLE, {len(failed)} sentences failed{reasons}"
    return f"Model: on; {used} sentences used it, {len(failed)} sentences failed{reasons}"
