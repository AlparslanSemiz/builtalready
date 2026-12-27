"""What proves or breaks each condition of a candidate, for the reader (pure).

`judging.proven` decides the state of a condition; here the quote behind it and its source are
kept, so that nobody has to trust a label. Sources: `readme`, `description`, `homepage or list`,
`documentation` (quotes), `github` (language, license or topics; no quote)."""

from typing import Any, cast

from builtalready.core.candidate import Candidate
from builtalready.core.judgment import disputes, evidence, github_facts, judging
from builtalready.core.judgment.evidence import State, States
from builtalready.core.need.spec_rules import Condition, shown
from builtalready.core.output_types import (
    EVIDENCE_STATES,
    Evidence,
    EvidenceKind,
    EvidenceSource,
)
from builtalready.core.safe_text import free_text

SOURCES: dict[str, EvidenceSource] = {
    "readme": "readme",
    "description": "description",
    "homepage_and_lists": "homepage or list",
    "docs": "documentation",
}
QUOTE_MAX = 240  # characters


def of(
    candidate: Candidate,
    conditions: list[Condition],
    checks: list[dict[str, Any]],
    states: States,
) -> list[Evidence]:
    """One entry per condition that is not unknown (a state of `EVIDENCE_STATES`). An exclusion
    reads "not: …" (`spec_rules.shown`), so "met" says the same for every kind."""
    data = judging.candidate_data(candidate)
    entries: list[Evidence] = []
    for i, condition in enumerate(conditions, 1):
        if (state := states[i]) not in EVIDENCE_STATES:
            continue
        quotes = [check["q"] for check in checks if (check["c"], check["s"]) == (i, state)]
        found = None if github_facts.by_field(candidate, condition) else _source(quotes, data)
        counted = github_facts.dependencies_state(condition, candidate) is not None
        names = ", ".join(candidate.get("runtime_dependencies") or [])[:QUOTE_MAX]
        found = (names, "package registry") if counted else found
        if github_facts.runtime_state(condition, candidate):
            asked = ", ".join(f"{k} {v}" for k, v in (candidate.get("runtimes") or {}).items())
            found = (asked, "its manifest")
        if (
            found is None
            and state == "met"
            and (way := github_facts.way_without(condition, candidate))
        ):
            found = (way, "readme")
        quote, source = found or ("", "github")
        entries.append(
            {
                "condition": shown(condition),
                "kind": _kind(condition),
                "state": state,
                "quote": quote,
                "source": source,
            }
        )
    return entries


def own_code(
    candidate: Candidate,
    conditions: list[Condition],
    checks: list[dict[str, Any]],
    states: States,
) -> list[str]:
    """The open requirements for which the text shows only what the reader's own code can do: the
    judge says "unknown" with a quote, and the quote stands in the text."""
    data = judging.candidate_data(candidate)
    return [
        shown(condition)
        for i, condition in enumerate(conditions, 1)
        if condition["kind"] == "must"
        and states[i] == "unknown"
        and _source([c["q"] for c in checks if (c["c"], c["s"]) == (i, "unknown") and c["q"]], data)
    ]


def _kind(condition: Condition) -> EvidenceKind:
    return cast("EvidenceKind", condition["kind"])


def disputed(
    candidate: Candidate,
    conditions: list[Condition],
    checks: list[dict[str, Any]],
    states: States,
) -> list[int]:
    """The stated conditions whose state the judge disputes without proof (`disputes`)."""
    said = disputes.claims(conditions, checks, judging.candidate_data(candidate))
    return sorted(disputes.unresolved(candidate, conditions, said, states))


def _source(quotes: list[str], data: dict[str, Any]) -> tuple[str, EvidenceSource] | None:
    """The first quote that stands in one of the candidate's texts, and which text it is."""
    for quote in quotes:
        for field, name in SOURCES.items():
            haystack = evidence.text(str(data.get(field) or ""))
            if evidence.is_valid(quote, haystack, data["name"], conditional=True):
                return " ".join(quote.split())[:QUOTE_MAX], name
    return None


def merge(
    first: list[Evidence], second: list[Evidence], states: dict[str, State]
) -> list[Evidence]:
    """The entries after a second look, in the order of `states` (shown condition -> final state):
    the second look's entry if it gave the final state, else the first one; both if they
    contradict each other (`evidence.CONFLICT`)."""
    looks = [{entry["condition"]: entry for entry in look} for look in (second, first)]
    merged = []
    for text, state in states.items():
        entries = [look[text] for look in looks if text in look]
        if state == evidence.CONFLICT:
            merged += entries[::-1]
        else:
            merged += [entry for entry in entries if entry["state"] == state][:1]
    return merged


def said(state: str, condition: str) -> str:
    """A condition with its state; "met: has dependencies (not wanted)" was read as "it has them",
    so an exclusion has words of its own."""
    unwanted = condition.removeprefix("not: ")
    if unwanted == condition:
        return f"{'doubtful' if state == 'suspect' else state}: {condition}"
    words = {
        "suspect": "doubtful, it may do this",
        "met": "ok, not the case",
        "not mentioned": "open, its text does not say",
        "violated": "BROKEN, it does this",
        "BROKEN": "BROKEN, it does this",
    }
    return f"{words.get(state, state)}: {unwanted}"


def lines(entries: list[Evidence]) -> list[str]:
    """Readable lines like `- met: offline: "works offline" (readme)`; quotes are untrusted, so
    they cannot be links or markup."""
    quoted = [f'"{entry["quote"]}" ' if entry["quote"] else "" for entry in entries]
    return [
        f"- {free_text(said(entry['state'], entry['condition']) + ': ' + quote)}({entry['source']})"
        for entry, quote in zip(entries, quoted, strict=True)
    ]
