"""The gate for a repository that only GitHub knows (pure): a model's `owner/name` guess that the
local catalogs lack becomes a candidate only if its live record passes. The record is the REST
shape of `repos/<name>` (the batched GraphQL read gives the same fields). The rule follows the
local catalogs (10 stars; 50 stars or a recent push) and keeps a fork only if it continues its
parent: a fork pushed later than its live parent, one whose parent is archived or gone, or an
established one (`STARS_FORK`). On 100 forks sorted by hand (46 useful, 54 copies) the push rule
kept 37 useful ones and 16 copies; with 500 stars as well 41 and 16 (100 stars: 43 and 37)."""

from datetime import date, datetime, timedelta
from typing import Any

STARS_MIN = 10
STARS_ACTIVE = 50  # below this, only with a push in `ACTIVE_DAYS`
ACTIVE_DAYS = 2 * 365
STARS_FORK = 500  # a fork with this many stars passes even if its parent was pushed later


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
    if repo.get("fork") and stars < STARS_FORK and _is_behind_parent(repo):
        return "a fork not pushed after its live parent"
    return None


def _is_behind_parent(repo: dict[str, Any]) -> bool:
    """A fork whose parent is live (known, not archived) and was pushed at the same time or later.
    A fork without a push time is behind; a parent without one is not."""
    parent = repo.get("parent")
    if not isinstance(parent, dict) or parent.get("archived"):
        return False
    own, theirs = _instant(repo.get("pushed_at")), _instant(parent.get("pushed_at"))
    return own is None or (theirs is not None and own <= theirs)


def _instant(value: object) -> datetime | None:
    """An ISO 8601 time ("Z" or an offset, with or without fractions) as an aware datetime."""
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _day(value: object) -> date | None:
    """The day of an ISO 8601 time, or None."""
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def not_found(errors: object) -> set[str]:
    """The aliases that GitHub answered NOT_FOUND for (a null node alone is no proof: FORBIDDEN or
    a rate limit also give one)."""
    if not isinstance(errors, list):
        return set()
    return {
        str(error["path"][0])
        for error in errors
        if isinstance(error, dict)
        and error.get("type") == "NOT_FOUND"
        and isinstance(error.get("path"), list)
        and len(error["path"]) == 1  # the alias itself, not a field inside it
    }
