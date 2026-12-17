"""Pure rules of the weekly scan for new tools (no I/O; used by `news.scan`): a candidate from
a GitHub GraphQL node, filtering of junk (the reasons are counted), ranking and the match with
`[[in_house]]`. The order is not by stars but by content, quality, time and updates: number of
independent sources x content x quality x recency x newness; stars only break ties. The rule
for inflated stars is general and can be explained: a young repository with `INFLATED_DAILY`+
stars per day that lacks at least two of these traces: forks, a release, topics."""

import re
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

from builtalready.core import ranking
from builtalready.core.parsing import Candidate, is_repo

BODY = (  # GraphQL repository fields (the body for `github_batch.query`)
    "nameWithOwner description stargazerCount pushedAt createdAt isArchived isFork "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 10) { nodes { topic "
    "{ name } } } releases { totalCount } forkCount"
)
INFLATED_DAILY, INFLATED_AGE, FORK_RATIO = 100, 180, 50  # stars/day; days; stars per fork
LIST = re.compile(
    r"\b(awesome|curated list|list of|tutorials?|course|homework|assignments?|lecture|"
    r"cheat ?sheets?|roadmap|interview questions|study notes|exercises)\b",
    re.IGNORECASE,
)
LIST_TOPICS = frozenset(
    {"awesome", "awesome-list", "list", "tutorial", "course", "homework"}
    | {"education", "interview", "roadmap", "cheatsheet", "book"}
)


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _number(node: dict, name: str) -> int:
    return _int((node.get(name) or {}).get("totalCount"))


def candidate(node: dict) -> Candidate:
    """Candidate from a GraphQL repository node (a missing field stays empty); `ValueError`
    if the repository name is malformed."""
    if not is_repo(name := node.get("nameWithOwner")):
        raise ValueError("malformed repository name")
    description = str(node.get("description") or "").strip()
    topics = [n["topic"]["name"] for n in (node.get("repositoryTopics") or {}).get("nodes", [])]
    return {
        "name": name,
        "url": f"https://github.com/{name}",  # the link only from the validated name
        "description": description,
        "topics": topics,
        "text": " ".join([name, description, *topics]),
        "stars": _int(node.get("stargazerCount")),
        "last_push": str(node.get("pushedAt") or "")[:10],
        "created": str(node.get("createdAt") or "")[:10],
        "license": ((node.get("licenseInfo") or {}).get("spdxId")) or "none",
        "language": (node.get("primaryLanguage") or {}).get("name") or "",
        "archived": bool(node.get("isArchived")),
        "fork": bool(node.get("isFork")),
        "version": _number(node, "releases"),
        "fork_count": _int(node.get("forkCount")),
    }


def days_ago(day: str, today: date) -> int | None:
    """Days from `day` (YYYY-MM-DD) to today; None if it cannot be read."""
    try:
        return max(0, (today - date.fromisoformat(day)).days)
    except ValueError:
        return None


def fork_trace(a: Candidate) -> bool:
    """Do the forks show use, compared with the stars (one fork per `FORK_RATIO` stars)?"""
    return a["fork_count"] * FORK_RATIO >= a["stars"]


def is_inflated(a: Candidate, today: date) -> bool:
    """A young repository (`INFLATED_AGE` days) with `INFLATED_DAILY`+ stars per day that lacks
    at least two of these traces: forks (one per `FORK_RATIO` stars), a release, a topic."""
    age = days_ago(a["created"], today)
    if age is None or age > INFLATED_AGE or a["stars"] < INFLATED_DAILY * max(age, 1):
        return False
    return sum((not fork_trace(a), not a["version"], not a["topics"])) >= 2


def is_list(a: Candidate) -> bool:
    """A list, course or homework repository: `LIST` matches its name or description (also
    awesome-x), or one of its topics is in `LIST_TOPICS`."""
    return bool(LIST.search(f"{a['name']} {a['description']}") or LIST_TOPICS & set(a["topics"]))


def reason_of(a: Candidate, today: date) -> str | None:
    """Reason for rejection (the first rule that holds) or None (the repository stays)."""
    rules = (
        ("fork", a["fork"]),
        ("archived", a["archived"]),
        ("no description", not a["description"]),
        ("no license", a["license"] == "none"),
        ("list or course repository", is_list(a)),
        ("possibly inflated stars", is_inflated(a, today)),
    )
    return next((name for name, holds in rules if holds), None)


def score(a: Candidate, source: int, today: date) -> float:
    """Independent sources x content (description of 5+ words, topic, language) x quality (known
    license, a release, fork trace) x recency (last push: 30 days 1, 180 days 0.75, then 0.5) x
    newness (1 up to 30 days after creation, falling to 0.5 at one year)."""
    content = (len(a["description"].split()) >= 5, bool(a["topics"]), bool(a["language"]))
    quality = (a["license"] not in ("none", "NOASSERTION"), a["version"] > 0, fork_trace(a))
    push, age = days_ago(a["last_push"], today), days_ago(a["created"], today)
    current = 0.5 if push is None or push > 180 else 0.75 if push > 30 else 1.0
    new = 0.5 if age is None else max(0.5, 1 - 0.5 * max(0, age - 30) / 335)
    sources_factor = 1 + 0.5 * (source - 1)
    return (
        sources_factor
        * (0.5 + 0.5 * sum(content) / 3)
        * (0.5 + 0.5 * sum(quality) / 3)
        * current
        * new
    )


def rank_all(candidates: Iterable[Candidate], today: date) -> list[Candidate]:
    """Sort by score, highest first (the score is stored in the candidate); stars break ties."""
    for a in candidates:
        a["score"] = round(score(a, len(a["sources"]), today), 3)
    return sorted(candidates, key=lambda a: (-a["score"], -a["stars"]))


def _full(a: Candidate, groups: list[set[str]]) -> bool:
    in_name = len(groups) > 1 or any(t in a["name"].lower() for k in groups for t in k)
    return in_name and ranking.relevance(a, groups) == 1


def relevant_to(
    candidates: Sequence[Candidate],
    in_house: Iterable[dict[str, Any]],
    dictionary: ranking.Dictionary,
) -> list[dict[str, str]]:
    """Repositories whose name, description or topics contain all terms of a stored
    `[[in_house]]` query (for a one-term query the term must be in the name too):
    `{in_house, query, name, url}`."""
    found = []
    for y in in_house:
        for query in y["queries"]:
            groups = ranking.term_groups(query, dictionary)
            found += [
                {"in_house": y["name"], "query": query, "name": a["name"], "url": a["url"]}
                for a in candidates
                if groups and _full(a, groups)
            ]
    return list({b["name"]: b for b in found}.values())
