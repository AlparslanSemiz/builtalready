"""Signs of quality that need no model: maintenance, license and use (pure)."""

import re
from datetime import date

from builtalready.core.parsing import Candidate


def last_date(candidate: Candidate) -> date | None:
    """Return the later of the last release and the last push, or None."""
    dates = [as_date(candidate.get(field)) for field in ("last_release", "last_push")]
    return max((day for day in dates if day), default=None)


def later_release(*dates: object) -> str:
    """The latest of release dates ("2026-12-17"), or "?" if none is a date: a package release and
    a GitHub release count alike, whichever arrives first."""
    days = [day for day in map(as_date, dates) if day]
    return max(days).isoformat() if days else "?"


def as_date(text: object) -> date | None:
    """The day of an ISO date ("2026-12-17"), or None for anything else."""
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:  # "2026-00-00"
        return None


def quality_notes(candidate: Candidate, today: date) -> list[str]:
    """Return notes that push a candidate down without eliminating it: archived, no update for 2
    years, no or unclear license, no sign of use (under 20 stars, no downloads or dependents), a
    retired latest version (Hex) or a discontinued package (pub.dev)."""
    last = last_date(candidate)
    stars = candidate.get("stars")
    sign_of_use = any(
        isinstance(candidate.get(field), int) and candidate[field] > 0
        for field in ("monthly_downloads", "dependents", "awesome", "brew_installs")
    )
    checks = [
        ("archived", bool(candidate.get("archived"))),
        ("no update for 2 years", last is not None and (today - last).days > 2 * 365),
        # GitHub did not detect one; that does not mean there is none
        ("no license detected", candidate.get("license") == "none"),
        ("unclear license", candidate.get("license") == "NOASSERTION"),
        ("no sign of use", isinstance(stars, int) and stars < 20 and not sign_of_use),
        ("the latest version is retired", candidate.get("package_status") == "retired"),
        ("the package is discontinued", candidate.get("package_status") == "discontinued"),
    ]
    return [note for note, applies in checks if applies]


NEGLECTED = {"archived", "no update for 2 years", "no sign of use"}


def is_neglected(candidate: Candidate, today: date) -> bool:
    """Tell whether nobody seems to use or maintain the tool (licenses are another matter)."""
    return not NEGLECTED.isdisjoint(quality_notes(candidate, today))


def is_established(candidate: Candidate, today: date) -> bool:
    """Tell whether many people rely on the tool and it is maintained: one strong sign is enough."""
    signs = {"stars": 1000, "monthly_downloads": 20_000, "dependents": 100, "awesome": 3}
    return not is_neglected(candidate, today) and any(
        isinstance(candidate.get(field), int) and candidate[field] >= least
        for field, least in signs.items()
    )
