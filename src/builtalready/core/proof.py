"""What proves or breaks each condition of a candidate, for the reader (pure).

`judging.proven` decides the state of a condition; here the quote behind it and its source are
kept, so that nobody has to trust a label. Sources: `readme`, `description`, `homepage or list`,
`documentation` (quotes), `github` (language, license or topics; no quote)."""

from typing import Any

from builtalready.core import evidence, github_facts, judging
from builtalready.core.parsing import Candidate, free_text
from builtalready.core.spec_rules import Condition

SOURCES = {
    "readme": "readme",
    "description": "description",
    "homepage_and_lists": "homepage or list",
    "docs": "documentation",
}
QUOTE_MAX = 240  # characters
GITHUB = {"quote": "", "source": "github"}


def of(
    candidate: Candidate,
    conditions: list[Condition],
    checks: list[dict[str, Any]],
    states: dict[int, str],
) -> list[dict[str, str]]:
    """One entry {condition, state, quote, source} per condition that is not unknown."""
    data = judging.candidate_data(candidate)
    entries = []
    for i, condition in enumerate(conditions, 1):
        if states[i] == "unknown":
            continue
        quotes = [check["q"] for check in checks if (check["c"], check["s"]) == (i, states[i])]
        found = None if _from_github(candidate, condition) else _source(quotes, data)
        entries.append({"condition": condition["text"], "state": states[i]} | (found or GITHUB))
    return entries


def _from_github(candidate: Candidate, condition: Condition) -> bool:
    """Does a field of GitHub decide the condition, whatever the README says?"""
    return condition.get("field") == "language" or (
        condition["kind"] != "job"
        and github_facts.license_state(
            condition["text"], condition["kind"], candidate.get("license")
        )
        is not None
    )


def _source(quotes: list[str], data: dict[str, Any]) -> dict[str, str] | None:
    """The first quote that stands in one of the candidate's texts, and which text it is."""
    for quote in quotes:
        for field, name in SOURCES.items():
            haystack = evidence.text(str(data.get(field) or ""))
            if evidence.is_valid(quote, haystack, data["name"], conditional=True):
                return {"quote": " ".join(quote.split())[:QUOTE_MAX], "source": name}
    return None


def merge(
    first: list[dict[str, str]], second: list[dict[str, str]], states: dict[str, str]
) -> list[dict[str, str]]:
    """The entries after a second look, in the order of `states` (condition text -> final state):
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


def lines(entries: list[dict[str, str]]) -> list[str]:
    """Readable lines like `- met: offline: "works offline" (readme)`; quotes are untrusted, so
    they cannot be links or markup."""
    quoted = [f'"{entry["quote"]}" ' if entry["quote"] else "" for entry in entries]
    return [
        f"- {entry['state']}: {free_text(entry['condition'] + ': ' + quote)}({entry['source']})"
        for entry, quote in zip(entries, quoted, strict=True)
    ]
