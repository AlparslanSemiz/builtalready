"""An unresolved disagreement blocks "use" and eliminates nothing (pure).

The judge has read the text, our proof rules only check its quotes. If it reports a violation of a
stated condition that they do not confirm (the quote is rejected or not there, or an earlier look
proved the condition), one of the two is wrong and nobody knows which. The same holds if GitHub's
topics speak against a tool that the judge cleared with a quote that stands in the text. The state
of the condition stays what the rules say; `judging.label` then gives no "fit", and
`verdict.details` names the condition. Only GitHub's exact fields (language, license) settle a
condition alone."""

from typing import Any

from builtalready.core.candidate import Candidate
from builtalready.core.judgment import evidence, github_facts
from builtalready.core.judgment.evidence import State, States
from builtalready.core.need.spec_rules import Condition

NOTE = "the judge reported a violation that could not be confirmed"
# these block "use" themselves
SETTLED: tuple[State, ...] = ("violated", evidence.SUSPECT, evidence.CONFLICT)


def claims(
    conditions: list[Condition], checks: list[dict[str, Any]], data: dict[str, Any]
) -> States:
    """What the judge says about each condition, proven or not: "violated", or "met" for an
    exclusion if the quote stands in the text and names it."""
    said: States = {}
    for check in checks:
        i = check["c"]
        if check["s"] == "violated":
            said[i] = "violated"
        elif check["s"] == "met" and 1 <= i <= len(conditions) and i not in said:
            entry = conditions[i - 1]
            if entry["kind"] == "must_not" and evidence.names(entry["text"], check["q"], data):
                said[i] = "met"
    return said


def unresolved(
    candidate: Candidate,
    conditions: list[Condition],
    said: States,
    states: States,
) -> set[int]:
    """The numbers of the stated conditions whose state the judge disputes."""
    found = set()
    for i, entry in enumerate(conditions, 1):
        if entry["origin"] != "stated" or entry["kind"] == "job" or states[i] in SETTLED:
            continue
        by_field = states[i] == "met" and github_facts.by_field(candidate, entry)
        by_topics = (
            said.get(i) == "met"
            and states[i] == "unknown"
            and (
                github_facts.build_state(
                    entry["text"], candidate.get("language"), candidate.get("topics") or []
                )
                == "violated"
            )
        )
        if (said.get(i) == "violated" and not by_field) or by_topics:
            found.add(i)
    return found
