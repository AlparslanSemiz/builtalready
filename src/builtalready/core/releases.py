"""Release dates of a candidate (pure). `last_release` is the later of the package's release and
GitHub's latest release. GitHub's date is kept apart in `github_release` (internal, never in the
output), so a package date can still replace another package date (the confirmed package over a
side package) while GitHub's date can only raise the result."""

import re
from datetime import date

from builtalready.core.candidate import Candidate


def as_date(text: object) -> date | None:
    """The day of an ISO date ("2026-12-17"), or None for anything else."""
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:  # "2026-00-00"
        return None


def latest(*texts: object) -> date | None:
    """The latest of the values that are ISO dates, or None."""
    return max((day for day in map(as_date, texts) if day), default=None)


def later(*texts: object) -> str:
    """The latest of the dates as "2026-12-17" (a timestamp counts by its first ten characters),
    or "?" if none is a date."""
    day = latest(*(text[:10] if isinstance(text, str) else text for text in texts))
    return day.isoformat() if day else "?"


def from_github(candidate: Candidate, published: object) -> None:
    """GitHub's latest release (never a draft or prerelease): kept apart, raises `last_release`."""
    candidate["github_release"] = later(published, candidate.get("github_release"))
    candidate["last_release"] = later(candidate.get("last_release"), candidate["github_release"])


def from_package(candidate: Candidate, published: object) -> None:
    """A package's release replaces the package date; GitHub's date can only raise it."""
    candidate["last_release"] = later(published, candidate.get("github_release"))


def merge(kept: Candidate, other: Candidate) -> None:
    """Two rows of one repository (a moved one): the later dates stay."""
    from_github(kept, other.get("github_release"))
    kept["last_release"] = later(kept.get("last_release"), other.get("last_release"))
