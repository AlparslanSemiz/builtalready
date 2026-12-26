"""Candidate rows (pure): building one from a GitHub answer, a link or an awesome README, checking
repository names, and merging the rows of one tool.

No I/O: the network is in `sources/`, ranking in `selection/ranking.py`."""

import re
from collections.abc import Callable, Iterable
from typing import Any, TypeGuard

from builtalready.core import releases
from builtalready.core.candidate import Candidate, by_name
from builtalready.core.word_match import matched, words

RepoResolver = Callable[[object], str | None]  # address → GitHub `owner/name` (from the I/O layer)
LIST_MAX = 6
DESCRIPTION_MAX = 350  # GitHub's limit for a repository description; other sources get the same
# repository name: no `..`, owner does not start with `.`, name is not a lone `.` (stays in the API)
REPO_NAME = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")
# a package name as a candidate's `name` shows it when there is no repository: npm may add a
# @scope/, a Go module path has more slashes (as `web_candidates.PACKAGE_NAME`); never `..`
PACKAGE_NAME = re.compile(r"(?!.*\.\.)@?[A-Za-z0-9][\w.-]*(?:/[\w.-]+)*")
PACKAGE_MAX = 100
GITHUB_LINK = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
LIST_ROW = re.compile(r"^\s*(?:[-*+]|\|)\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*(.*)$")
# table columns; "?" when unknown
METRICS = ("stars", "last_push", "last_release", "license", "usage", "open_issues", "owner",
           "scorecard")  # fmt: skip


def is_repo(name: object) -> TypeGuard[str]:
    """Tell whether `name` is an `owner/name` safe to put in a GitHub API path (`REPO_NAME`)."""
    return isinstance(name, str) and bool(REPO_NAME.fullmatch(name))


def is_tool_name(name: object) -> TypeGuard[str]:
    """Tell whether `name` names a tool as a result lists it: `owner/name`, or a package name
    (`PACKAGE_NAME`, at most `PACKAGE_MAX` characters) when there is no repository."""
    return is_repo(name) or (
        isinstance(name, str) and len(name) <= PACKAGE_MAX and bool(PACKAGE_NAME.fullmatch(name))
    )


def candidate_from_repo(repo: dict[str, Any]) -> Candidate:
    """Build a candidate row from a GitHub repository object; missing fields stay "?" (a REST
    object has no release date, `github_batch.rest_shape` adds `latest_release_at`). A
    malformed `full_name` (with `..`, say) raises `ValueError`: this is the only way a repository
    name reaches an API path."""
    if not is_repo(name := repo.get("full_name")):
        raise ValueError("malformed repository name")
    topics = [topic for topic in _typed(repo.get("topics"), list, []) if isinstance(topic, str)]
    description = _typed(repo.get("description"), str, "")
    stars = repo.get("stargazers_count")
    link = repo.get("html_url")
    if not (isinstance(link, str) and link.startswith("https://github.com/")):
        link = f"https://github.com/{name}"
    license_info = _typed(repo.get("license"), dict, {})
    return {
        "name": name,
        "url": link,
        "stars": stars if isinstance(stars, int) and not isinstance(stars, bool) else "?",
        "last_push": _day_text(repo.get("pushed_at")),
        "created": _day_text(repo.get("created_at")),
        "homepage": _typed(repo.get("homepage"), str, "") or "?",
        "license": _typed(license_info.get("spdx_id"), str, "") or "none",
        "open_issues": _typed(repo.get("open_issues_count"), int, "?"),
        "owner": _owner_text(repo),
        "scorecard": "?",
        "last_release": releases.later(repo.get("latest_release_at")),
        "github_release": releases.later(repo.get("latest_release_at")),
        "usage": "?",
        "sources": [],
        "language": _typed(repo.get("language"), str, ""),
        "archived": bool(repo.get("archived")),
        "text": " ".join([name, description, *topics]),
        "topics": topics,
        "description": description or "?",
    }


def _typed(value: object, kind: type, default: Any) -> Any:
    """Return a JSON field's value, or `default` if it has the wrong type."""
    return value if isinstance(value, kind) else default


def _day_text(timestamp: object) -> str:
    """The day of a GitHub timestamp ("2026-12-17"), or "?"."""
    return (_typed(timestamp, str, "") or "?")[:10]


def _owner_text(repo: dict[str, Any]) -> str:
    """The owner cell: organization, person or "?", marked if the repository is archived."""
    kind = _typed(repo.get("owner"), dict, {}).get("type")
    label = {"Organization": "organization", "User": "person"}.get(str(kind), "?")
    return label + (" · archived" if repo.get("archived") else "")


def repo_list(found: object) -> tuple[list[tuple[int, Candidate]], int]:
    """Return the repository objects of a GitHub page as (original rank, candidate) and the
    number of malformed items; a broken item drops only itself. Raise `TypeError` for a
    non-list."""
    if not isinstance(found, list):
        raise TypeError("not a list of items")
    good, broken = [], 0
    for rank, repo in enumerate(found, 1):
        try:
            good.append((rank, candidate_from_repo(repo)))
        except (ValueError, AttributeError, TypeError):
            broken += 1
    return good, broken


def empty_candidate(name: str, link: str) -> Candidate:
    """Build an empty candidate row with unknown (`?`) metrics."""
    return {
        "name": name,
        "url": link,
        "stars": "?",
        "last_push": "?",
        "last_release": "?",
        "license": "?",
        "usage": "?",
        "open_issues": "?",
        "owner": "?",
        "scorecard": "?",
        "sources": [],
    }


def candidate_from_link(title: str, link: str) -> Candidate:
    """Build a repository candidate if the link is a GitHub repository with a valid name, else an
    empty candidate named by the title."""
    found = GITHUB_LINK.fullmatch(link)
    if found and REPO_NAME.fullmatch(found.group(1)):
        return empty_candidate(found.group(1), f"https://github.com/{found.group(1)}")
    return empty_candidate(title, link)


def search_list(text: str, query: str) -> list[Candidate]:
    """Return the rows of an awesome README with a query word in the title, best match first."""
    query_words, scored = words(query), []
    threshold = (len(query_words) + 1) // 2  # at least half the words in title or description
    for row in text.splitlines():
        found = LIST_ROW.match(row)
        if not found or found.group(1).startswith("!"):
            continue
        title, link, description = found.groups()
        in_title = matched(query_words, title)
        in_row = matched(query_words, f"{title} {description}")
        if in_title and in_row >= threshold:
            scored.append((in_title * 2 + in_row, title, link, description))
    scored.sort(key=lambda entry: -entry[0])
    return [
        {
            **candidate_from_link(title, link),
            "description": description.strip(" -\u2013\u2014:") or "?",
        }
        for _, title, link, description in scored[:LIST_MAX]
    ]


def merge_texts(kept: Candidate, other: Candidate) -> None:
    """Add another source's text (for relevance: "tmux source code" + "Terminal multiplexer") and
    merge the package manager lists."""
    if (text := other.get("text")) and text not in (kept.get("text") or ""):
        kept["text"] = f"{kept.get('text') or ''} {text}".strip()
    for package in other.get("packaged_in", []):
        packaged_in = kept.setdefault("packaged_in", [])
        if package not in packaged_in:
            packaged_in.append(package)


def fill(kept: Candidate, other: Candidate) -> None:
    """Replace "?" or None with known values from the same candidate's row in another source;
    GitHub's release date of the other row follows the release rule (`releases.from_github`)."""
    row = by_name(kept)
    for field, value in other.items():
        if field == "github_release":
            releases.from_github(kept, value)
        elif row.get(field, "?") in ("?", None) and value not in ("?", None):
            row[field] = value


def add_candidates(candidates: dict[str, Candidate], new: Iterable[Candidate], source: str) -> None:
    """Add candidates, one row per repository (case-insensitive): sources merge, known values
    replace "?", texts and package lists merge."""
    for candidate in new:
        kept = candidates.setdefault(candidate["name"].lower(), candidate)
        if kept is not candidate and "rrf" in candidate:
            kept["rrf"] = kept.get("rrf", 0.0) + candidate["rrf"]  # source ranks add up
        fill(kept, candidate)
        if kept is not candidate:
            merge_texts(kept, candidate)
        label = f"{source} ({candidate['hn']})" if "hn" in candidate else source
        if label not in kept["sources"]:
            kept["sources"].append(label)
