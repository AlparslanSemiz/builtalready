"""What a quick search can tell about exclusions (pure): a tool whose topics or description name
what the need excludes gets a warning and stands behind the others that do the job. That is a
reason to look, no proof: "supports Postgres or Redis" names Redis too. A judge that has a verdict
looked at the exclusions itself."""

import re

from builtalready.core.candidate import Candidate
from builtalready.core.judgment.alternatives import STORES
from builtalready.core.need import query_conditions
from builtalready.core.result import Result

OWN = frozenset({"sqlite", "memory", "in-memory", "sql"})  # needs no service
# "no Redis", "without needing Redis", "instead of Redis", "a Redis alternative", "Redis-free"
DENIED_BEFORE = re.compile(
    r"\b(?:no|not|non|never|without|instead\s+of|replac\w+|alternatives?\s+(?:to|for)|zero|n['\u2019]t"
    r"|drop-in)\b[\s-]*(?:(?:need\w*|requir\w*|us(?:e|es|ing)|depend\w*|on|for|a|an|any|the)\s+)*$",
    re.IGNORECASE,
)
DENIED_AFTER = re.compile(r"[\s-]*(?:free\b|less\b|alternative|replacement|not\s)", re.IGNORECASE)


def excluded(result: Result) -> frozenset[str]:
    """The things that the need excludes, by name; empty after a verdict."""
    if (result.get("judge") or {}).get("verdict"):
        return frozenset()
    stated = [
        condition["text"]
        for condition in (result.get("spec") or {}).get("must_not", [])
        if condition.get("origin") != "assumed"
    ]
    refused = query_conditions.refused_words(result.get("query", ""))
    return frozenset(query_conditions.excluded_names([*stated, *refused]))


def warnings(candidate: Candidate, names: frozenset[str]) -> list[str]:
    """One warning per excluded thing that the topics (asynq: `redis`) or the description name."""
    topics = {str(topic).lower() for topic in candidate.get("topics") or []}
    description = str(candidate.get("description") or "")
    found = []
    for name in sorted(names):
        if name in topics:
            found.append(f"its topics name what you exclude: {name} (it may be optional)")
        elif _is_named(description, name):
            found.append(f"its description names what you exclude: {name} (it may be optional)")
    return found


def counts_against(candidate: Candidate, names: frozenset[str]) -> bool:
    """Does what it names speak against the tool? Not if it names another store too ("Redis,
    Memcached or memory": rate-limiter-flexible): then the excluded one is a choice."""
    if not warnings(candidate, names):
        return False
    topics = " ".join(str(topic) for topic in candidate.get("topics") or [])
    said = f"{candidate.get('description') or ''} {topics}".lower()
    others = (STORES | OWN) - names
    return not any(re.search(rf"(?<!\w){re.escape(other)}(?!\w)", said) for other in others)


def _is_named(text: str, name: str) -> bool:
    return any(
        not DENIED_BEFORE.search(text[: place.start()])
        and not DENIED_AFTER.match(text[place.end() :])
        for place in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE)
    )
