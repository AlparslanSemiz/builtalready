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

from builtalready.core.candidate import NewsCandidate, NewsRepository
from builtalready.core.candidate_rows import is_repo
from builtalready.core.need import search_terms
from builtalready.core.selection import ranking

BODY = (  # GraphQL repository fields (the body for `github_batch.query`)
    "nameWithOwner description stargazerCount pushedAt createdAt isArchived isFork "
    "licenseInfo { spdxId } primaryLanguage { name } repositoryTopics(first: 10) { nodes { topic "
    "{ name } } } releases { totalCount } forkCount"
)
INFLATED_DAILY = 100  # stars per day
INFLATED_AGE = 180  # days
FORK_RATIO = 50  # stars per fork
LIST = re.compile(
    r"\b(awesome|curated list|list of|tutorials?|course|homework|assignments?|lecture|"
    r"cheat ?sheets?|roadmap|interview questions|study notes|exercises)\b",
    re.IGNORECASE,
)
LIST_TOPICS = frozenset(
    {"awesome", "awesome-list", "list", "tutorial", "course", "homework"}
    | {"education", "interview", "roadmap", "cheatsheet", "book"}
)


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _total_count(node: dict, name: str) -> int:
    return _count((node.get(name) or {}).get("totalCount"))


def candidate(node: dict) -> NewsRepository:
    """Candidate from a GraphQL repository node (a missing field stays empty); `ValueError`
    if the repository name is malformed."""
    if not is_repo(name := node.get("nameWithOwner")):
        raise ValueError("malformed repository name")
    description = str(node.get("description") or "").strip()
    topics = [
        topic_node["topic"]["name"]
        for topic_node in (node.get("repositoryTopics") or {}).get("nodes", [])
    ]
    return {
        "name": name,
        "url": f"https://github.com/{name}",  # the link only from the validated name
        "description": description,
        "topics": topics,
        "text": " ".join([name, description, *topics]),
        "stars": _count(node.get("stargazerCount")),
        "last_push": str(node.get("pushedAt") or "")[:10],
        "created": str(node.get("createdAt") or "")[:10],
        "license": ((node.get("licenseInfo") or {}).get("spdxId")) or "none",
        "language": (node.get("primaryLanguage") or {}).get("name") or "",
        "archived": bool(node.get("isArchived")),
        "fork": bool(node.get("isFork")),
        "version": _total_count(node, "releases"),
        "fork_count": _count(node.get("forkCount")),
    }


def days_ago(day: str, today: date) -> int | None:
    """Days from `day` (YYYY-MM-DD) to today; None if it cannot be read."""
    try:
        return max(0, (today - date.fromisoformat(day)).days)
    except ValueError:
        return None


def fork_trace(candidate: NewsRepository) -> bool:
    """Do the forks show use, compared with the stars (one fork per `FORK_RATIO` stars)?"""
    return candidate["fork_count"] * FORK_RATIO >= candidate["stars"]


def is_inflated(candidate: NewsRepository, today: date) -> bool:
    """A young repository (`INFLATED_AGE` days) with `INFLATED_DAILY`+ stars per day that lacks
    at least two of these traces: forks (one per `FORK_RATIO` stars), a release, a topic."""
    age = days_ago(candidate["created"], today)
    if age is None or age > INFLATED_AGE or candidate["stars"] < INFLATED_DAILY * max(age, 1):
        return False
    return sum((not fork_trace(candidate), not candidate["version"], not candidate["topics"])) >= 2


def is_list(candidate: NewsRepository) -> bool:
    """A list, course or homework repository: `LIST` matches its name or description (also
    awesome-x), or one of its topics is in `LIST_TOPICS`."""
    return bool(
        LIST.search(f"{candidate['name']} {candidate['description']}")
        or LIST_TOPICS & set(candidate["topics"])
    )


def reason_of(candidate: NewsRepository, today: date) -> str | None:
    """Reason for rejection (the first rule that holds) or None (the repository stays)."""
    checks = (
        ("fork", candidate["fork"]),
        ("archived", candidate["archived"]),
        ("no description", not candidate["description"]),
        ("no license", candidate["license"] == "none"),
        ("list or course repository", is_list(candidate)),
        ("possibly inflated stars", is_inflated(candidate, today)),
    )
    return next((name for name, holds in checks if holds), None)


def score(candidate: NewsRepository, source_count: int, today: date) -> float:
    """Independent sources x content (description of 5+ words, topic, language) x quality (known
    license, a release, fork trace) x recency (last push: 30 days 1, 180 days 0.75, then 0.5) x
    newness (1 up to 30 days after creation, falling to 0.5 at one year)."""
    content = (
        len(candidate["description"].split()) >= 5,
        bool(candidate["topics"]),
        bool(candidate["language"]),
    )
    quality = (
        candidate["license"] not in ("none", "NOASSERTION"),
        candidate["version"] > 0,
        fork_trace(candidate),
    )
    push = days_ago(candidate["last_push"], today)
    if push is None or push > 180:
        current = 0.5
    elif push > 30:
        current = 0.75
    else:
        current = 1.0
    age = days_ago(candidate["created"], today)
    new = 0.5 if age is None else max(0.5, 1 - 0.5 * max(0, age - 30) / 335)
    sources_factor = 1 + 0.5 * (source_count - 1)
    return (
        sources_factor
        * (0.5 + 0.5 * sum(content) / 3)
        * (0.5 + 0.5 * sum(quality) / 3)
        * current
        * new
    )


def rank_all(candidates: Iterable[NewsCandidate], today: date) -> list[NewsCandidate]:
    """Sort by score, highest first (the score is stored in the candidate); stars break ties."""
    for candidate in candidates:
        candidate["score"] = round(score(candidate, len(candidate["sources"]), today), 3)
    return sorted(
        candidates, key=lambda candidate: (-candidate.get("score", 0.0), -candidate["stars"])
    )


def _matches_all_terms(candidate: NewsRepository, groups: list[set[str]]) -> bool:
    in_name = len(groups) > 1 or any(
        term in candidate["name"].lower() for group in groups for term in group
    )
    return in_name and ranking.relevance(candidate, groups) == 1


def relevant_to(
    candidates: Sequence[NewsRepository],
    in_house: Iterable[dict[str, Any]],
    dictionary: search_terms.Dictionary,
) -> list[dict[str, str]]:
    """Repositories whose name, description or topics contain all terms of a stored
    `[[in_house]]` query (for a one-term query the term must be in the name too):
    `{in_house, query, name, url}`, once per repository and in-house part."""
    found = []
    for tool in in_house:
        for query in tool["queries"]:
            groups = search_terms.term_groups(query, dictionary)
            found += [
                {
                    "in_house": tool["name"],
                    "query": query,
                    "name": candidate["name"],
                    "url": candidate["url"],
                }
                for candidate in candidates
                if groups and _matches_all_terms(candidate, groups)
            ]
    return list({(hit["in_house"], hit["name"]): hit for hit in found}.values())
