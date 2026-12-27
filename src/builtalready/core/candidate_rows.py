"""Candidate rows (pure): building one from a GitHub answer, checking repository names, and merging
the rows of one tool. Rows from links are in `texts/linked_tools.py`.

No I/O: the network is in `sources/`, ranking in `selection/ranking.py`."""

import re
from collections.abc import Callable, Iterable
from typing import Any, TypeGuard

from builtalready.core import releases
from builtalready.core.candidate import Candidate, by_name

RepoResolver = Callable[[object], str | None]  # address → GitHub `owner/name` (from the I/O layer)
DESCRIPTION_MAX = 350  # GitHub's limit for a repository description; other sources get the same
# Repository name. No dot in the owner: GitHub allows none, and `modernc.org/sqlite` is a Go module.
# Otherwise the owner is not checked closely: old accounts have odd names such as `odd-`. No `..`
# and no lone `.` as the name, so an API path stays inside `repos/`.
REPO_NAME = re.compile(r"(?!.*\.\.)[\w-]+/(?!\.$)[\w.-]+")
# a package name as a candidate's `name` shows it when there is no repository: npm may add a
# @scope/, a Go module path has more slashes (as `web_candidates.PACKAGE_NAME`); never `..`
PACKAGE_NAME = re.compile(r"(?!.*\.\.)@?[A-Za-z0-9][\w.-]*(?:/[\w.-]+)*", re.ASCII)
PACKAGE_MAX = 100


def is_repo(name: object) -> TypeGuard[str]:
    """Tell whether `name` is an `owner/name` safe to put in a GitHub API path (`REPO_NAME`)."""
    return isinstance(name, str) and bool(REPO_NAME.fullmatch(name))


def is_tool_name(name: object) -> TypeGuard[str]:
    """Tell whether `name` names a tool as a result lists it: `owner/name`, or a package name
    (`PACKAGE_NAME`, at most `PACKAGE_MAX` characters) when there is no repository."""
    return is_repo(name) or (
        isinstance(name, str) and len(name) <= PACKAGE_MAX and bool(PACKAGE_NAME.fullmatch(name))
    )


class PrivateRepositoryError(ValueError):
    """A repository that only the user's GitHub login can see, or one of another GitHub server.
    It is no candidate: its name and texts must not reach another service or a model."""


def candidate_from_repo(repo: dict[str, Any]) -> Candidate:
    """Build a candidate row from a GitHub repository object; missing fields stay "?" (a REST
    object has no release date, `github_batch.rest_shape` adds `latest_release_at`). A
    malformed `full_name` (with `..`, say) raises `ValueError`: this is the only way a repository
    name reaches an API path. A private repository, or one that is not on github.com, raises
    `PrivateRepositoryError`."""
    if repo.get("private"):
        raise PrivateRepositoryError("private repository")
    if not is_repo(name := repo.get("full_name")):
        raise ValueError("malformed repository name")
    topics = [topic for topic in _typed(repo.get("topics"), list, []) if isinstance(topic, str)]
    description = _typed(repo.get("description"), str, "")
    stars = repo.get("stargazers_count")
    link = repo.get("html_url")
    if not isinstance(link, str) or not link:
        link = f"https://github.com/{name}"
    if not link.startswith("https://github.com/"):
        raise PrivateRepositoryError("not on github.com")
    license_info = _typed(repo.get("license"), dict, {})
    row: Candidate = {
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
        "sources": [],
        "language": _typed(repo.get("language"), str, ""),
        "archived": bool(repo.get("archived")),
        "text": " ".join([name, description, *topics]),
        "topics": topics,
        "description": description or "?",
    }
    parent = _typed(repo.get("parent"), dict, {}).get("full_name")
    if repo.get("fork") and is_repo(parent):
        row["fork_of"] = parent
    return row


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
    number of malformed items; a broken item drops only itself, a private repository is left out
    without a word. Raise `TypeError` for a non-list."""
    if not isinstance(found, list):
        raise TypeError("not a list of items")
    good, broken = [], 0
    for rank, repo in enumerate(found, 1):
        try:
            good.append((rank, candidate_from_repo(repo)))
        except PrivateRepositoryError:
            continue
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
        "open_issues": "?",
        "owner": "?",
        "scorecard": "?",
        "sources": [],
    }


def merge_texts(kept: Candidate, other: Candidate) -> None:
    """Add another source's text (for relevance: "tmux source code" + "Terminal multiplexer") and
    merge the package manager lists."""
    if (text := other.get("text")) and text not in (kept.get("text") or ""):
        kept["text"] = f"{kept.get('text') or ''} {text}".strip()
    for package in other.get("packaged_in", []):
        packaged_in = kept.setdefault("packaged_in", [])
        if package not in packaged_in:
            packaged_in.append(package)


INTERNAL = ("catalog_stale", "extra_channel", "usage_unread")  # about one row, not the tool


COUNTS = ("monthly_downloads", "total_downloads", "dependents")
USE = (*COUNTS, "ecosystem", "package", "top_packages", "downloads_of")  # counts and their package


def _fill_use(kept: Candidate, other: Candidate) -> None:
    """Counts belong to one package, so they are taken over together with it, and only if the kept
    row has none."""
    row, new = by_name(kept), by_name(other)
    if any(row.get(field) for field in COUNTS) or not any(new.get(field) for field in COUNTS):
        return
    for field in USE:
        row.pop(field, None)
        if field in new:
            row[field] = new[field]


def fill(kept: Candidate, other: Candidate) -> None:
    """Replace "?" or None with known values from the same candidate's row in another source;
    GitHub's release date of the other row follows the release rule (`releases.from_github`), use
    comes with its package (`_fill_use`)."""
    row = by_name(kept)
    _fill_use(kept, other)
    has_use = any(row.get(field) for field in COUNTS)
    for field, value in other.items():
        if field in INTERNAL or (has_use and field in USE):
            continue
        if field == "github_release":
            releases.from_github(kept, value)
        elif row.get(field, "?") in ("?", None) and value not in ("?", None):
            row[field] = value


def merge_recipes(kept: Candidate, other: Candidate) -> None:
    """Add the recipes of the other row, each once."""
    if recipes := other.get("recipes"):
        kept["recipes"] = list(dict.fromkeys([*kept.get("recipes", []), *recipes]))


def merge_rows(kept: Candidate, other: Candidate) -> None:
    """Put everything that another row knows about the same tool into the kept one: unknown values,
    texts, package managers, recipes, sources; of the list counts the larger one."""
    fill(kept, other)
    merge_texts(kept, other)
    merge_recipes(kept, other)
    kept["sources"] = list(dict.fromkeys([*kept["sources"], *other["sources"]]))
    kept["awesome"] = max(kept.get("awesome", 0), other.get("awesome", 0))
    kept["listed_in"] = max(kept.get("listed_in", 0), other.get("listed_in", 0))


def is_another_package(kept: Candidate, other: Candidate) -> bool:
    """Tell whether two rows of one name are packages of two registries, not one repository."""
    registries = {kept.get("ecosystem"), other.get("ecosystem")} - {None}
    return not is_repo(kept["name"]) and len(registries) > 1


def add_candidates(candidates: dict[str, Candidate], new: Iterable[Candidate], source: str) -> None:
    """Add candidates, one row per repository (case-insensitive): sources merge, known values
    replace "?", texts and package lists merge. A row is known by its name, so of two packages of
    the same name in different registries, both without a repository, only the first stays; the
    other one's facts are not mixed into it."""
    for candidate in new:
        kept = candidates.setdefault(candidate["name"].lower(), candidate)
        if is_another_package(kept, candidate):
            continue
        if kept is not candidate and "rrf" in candidate:
            kept["rrf"] = kept.get("rrf", 0.0) + candidate["rrf"]  # source ranks add up
        fill(kept, candidate)
        if kept is not candidate:
            merge_texts(kept, candidate)
        label = f"{source} ({candidate['hn']})" if "hn" in candidate else source
        if label not in kept["sources"]:
            kept["sources"].append(label)
