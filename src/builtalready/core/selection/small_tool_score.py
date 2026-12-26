"""Score for small tools in lists without live stars (main and fresh catalog; pure).

Content, quality and freshness stand in for stars. Content weighs most: the list's bm25 rank and
how many query terms match (`ranking.relevance`: name, description, topics). Quality uses only
fields in the file: a real description (3+ words), license, topics, not archived (forks are not
in the catalog). Freshness is the age of the last push relative to the catalog's freeze date: no
penalty up to 1 year, down to `OLD` at 3 years. An archived candidate, or one not pushed for 3+
years, is also multiplied by `OLD`; it falls behind but is not dropped. Stars only break ties."""

from collections.abc import Sequence
from datetime import date

from builtalready.core.candidate import Candidate
from builtalready.core.selection import ranking

# content = rank weight / rank + (1 - rank weight) * relevance
WEIGHT = {"rank": 0.5, "quality": 0.3, "freshness": 1.0}
OLD = 0.5  # multiplier for an archived candidate or one not pushed for 3+ years
YEAR = 365.25  # days


def age_years(candidate: Candidate, frozen: date) -> float | None:
    """Return the last push's age in years at the freeze date, or None if the date is missing or
    broken."""
    try:
        push = date.fromisoformat(str(candidate.get("catalog", {}).get("last_push", ""))[:10])
    except ValueError:
        return None
    return max(0.0, (frozen - push).days / YEAR)


def freshness(candidate: Candidate, frozen: date) -> float:
    """Return 1 up to one year, falling linearly to `OLD` at three years; 1 without a date (no
    made-up penalty)."""
    age = age_years(candidate, frozen)
    return 1.0 if age is None or age <= 1 else max(OLD, 1 - (1 - OLD) * (age - 1) / 2)


def quality(candidate: Candidate) -> float:
    """Return 0-1 from the file's fields, equal shares: description of 3+ words, license, topics,
    not archived."""
    catalog = candidate.get("catalog", {})
    marks = (
        len(str(candidate.get("description") or "").split()) >= 3,
        catalog.get("license", "none") != "none",
        bool(candidate.get("topics")),
        not catalog.get("archived"),
    )
    return sum(marks) / len(marks)


def score(candidate: Candidate, rank: int, groups: Sequence[set[str]], frozen: date) -> float:
    """Return content * quality share * freshness, times `OLD` if archived or not pushed for 3+
    years."""
    content = WEIGHT["rank"] / rank + (1 - WEIGHT["rank"]) * ranking.relevance(candidate, groups)
    age = age_years(candidate, frozen)
    is_old = candidate.get("catalog", {}).get("archived") or (age is not None and age > 3)
    fresh_share = 1 - WEIGHT["freshness"] * (1 - freshness(candidate, frozen))
    quality_share = 1 - WEIGHT["quality"] * (1 - quality(candidate))
    return content * quality_share * fresh_share * (OLD if is_old else 1)


def rank_all(
    candidates: list[Candidate], groups: Sequence[set[str]], frozen: date
) -> list[Candidate]:
    """Sort by score, highest first; the catalog's (stale) stars only break ties."""
    scored = [
        (score(candidate, rank, groups, frozen), candidate)
        for rank, candidate in enumerate(candidates, 1)
    ]
    scored.sort(key=lambda pair: (-pair[0], -_stars(pair[1])))
    return [candidate for _, candidate in scored]


def _stars(candidate: Candidate) -> int:
    stars = candidate.get("catalog", {}).get("stars")
    return stars if isinstance(stars, int) else 0
