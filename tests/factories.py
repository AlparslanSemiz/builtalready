"""Typed builders for the three structures tests make most: a candidate row, a search result and
a GitHub repository answer. Each one starts complete, as the product creates it, so a new field
needs one edit here; a test names only the fields it is about."""

from typing import Any

from builtalready.core.candidate import Candidate, by_name
from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.result import Result


def candidate(name: str = "o/r", **fields: object) -> Candidate:
    """A full row with unknown (`?`) measures and the GitHub address of `name`; `fields` replace
    or add values."""
    row = empty_candidate(name, f"https://github.com/{name}")
    by_name(row).update(fields)
    return row


def result(*candidates: Candidate, **fields: object) -> Result:
    """A complete result of a search: every source answered, no model line."""
    made: Result = {
        "query": "a need",
        "registry_matches": [],
        "candidates": list(candidates),
        "sources_checked": ["github-search"],
        "unavailable": {},
        "not_applicable": {},
        "model": "",
    }
    made.update(fields)  # pyright: ignore[reportArgumentType, reportCallIssue]
    return made


def repo_answer(name: str = "o/r", **fields: object) -> dict[str, Any]:
    """A repository object as GitHub's REST API gives it (only the fields the product reads)."""
    return {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": "",
        "topics": [],
        "stargazers_count": 10,
        "open_issues_count": 0,
        "pushed_at": "2026-12-01T00:00:00Z",
        "created_at": "2025-01-01T00:00:00Z",
        "license": {"spdx_id": "MIT"},
        "language": "Python",
        "homepage": "",
        "owner": {"type": "User"},
        "archived": False,
    } | fields


def without_facts(packages):
    """Package entries with the proof alone, without `signed` and `first_published`."""
    facts = ("signed", "first_published")
    return packages and [{k: v for k, v in entry.items() if k not in facts} for entry in packages]
