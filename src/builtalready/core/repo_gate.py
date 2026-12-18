"""The gate for a repository that only GitHub knows (pure): a model's `owner/name` guess that the
local catalogs lack becomes a candidate only if its live record passes. The record is the REST
shape of `repos/<name>` (the batched GraphQL read gives the same fields). The rule follows the
local catalogs (10 stars; 50 stars or a recent push) and keeps a fork only if it continues its
parent: a fork pushed later than its live parent, or one whose parent is archived or gone
(100 forks sorted by hand: "pushed later" kept 35 of 46 useful ones and 15 of 54 copies)."""

from datetime import date, timedelta
from typing import Any

STARS_MIN = 10
STARS_ACTIVE = 50  # below this, only with a push in `ACTIVE_DAYS`
ACTIVE_DAYS = 2 * 365


def refusal(repo: dict[str, Any], today: date) -> str | None:
    """Why the repository is not admitted, or None if it passes."""
    stars = repo.get("stargazers_count")
    if repo.get("archived"):
        return "archived"
    if not isinstance(stars, int) or stars < STARS_MIN:
        return f"under {STARS_MIN} stars"
    pushed = _day(repo.get("pushed_at"))
    if stars < STARS_ACTIVE and (pushed is None or pushed < today - timedelta(ACTIVE_DAYS)):
        return f"under {STARS_ACTIVE} stars and no push in two years"
    if repo.get("fork") and _behind(repo):
        return "a fork not pushed after its live parent"
    return None


def _behind(repo: dict[str, Any]) -> bool:
    """A fork whose parent is live (known, not archived) and was pushed at the same time or later.
    Both times are ISO 8601 in UTC, so the strings compare in time order."""
    parent = repo.get("parent")
    if not isinstance(parent, dict) or parent.get("archived"):
        return False
    return str(repo.get("pushed_at") or "") <= str(parent.get("pushed_at") or "")


def _day(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
