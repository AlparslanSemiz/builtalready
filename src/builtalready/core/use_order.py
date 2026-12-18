"""The last order of a quick search (pure): among the tools that do the job, and among those that
do a part, a repository that hardly anybody uses stands after the others.

Registry searches bring in packages with a few stars whose small download counts come from mirrors
and robots; the relevance check reads only names and descriptions, so they could stand between
tools that thousands use. Measured on 207 recorded quick searches: no accepted tool left the top 3,
none lost its first place, and the mean reciprocal rank went from 0.904 to 0.905. `yes` stays
before `part`, and unknown stars ("?": a package without a repository, another forge) are no
penalty. Only the order changes; the row's own stars and usage show why it stands lower."""

from builtalready.core.parsing import Candidate

HELPFUL = ("yes", "part")  # `match` values of the relevance check that help
STARS = 50  # a known number below this, without another sign, is little use
# monthly downloads that count as use; robots download a new crate less often than an npm or PyPI
# package (3,724 a month for an npm package with 3 stars)
DOWNLOADS, CRATE_DOWNLOADS = 10_000, 3_000


def is_little_used(candidate: Candidate) -> bool:
    """Tell whether a repository has a known number of stars under `STARS` and no other sign of
    use: enough monthly downloads, a dependent, a list, a Homebrew formula or a need text."""
    stars = candidate.get("stars")
    if not isinstance(stars, int) or stars >= STARS:
        return False
    least = CRATE_DOWNLOADS if candidate.get("ecosystem") == "cargo" else DOWNLOADS
    signs = (
        _count(candidate, "monthly_downloads") >= least,
        _count(candidate, "dependents") > 0,
        _count(candidate, "awesome") > 0,
        _count(candidate, "listed_in") > 0,
        _count(candidate, "brew_installs") > 0 or bool(candidate.get("packaged_in")),
        bool(candidate.get("recipes")),
    )
    return not any(signs)


def little_used_last(candidates: list[Candidate]) -> list[Candidate]:
    """The leading rows that the relevance check marked as helpful, little-used ones last inside
    `yes` and inside `part` (stable: otherwise the order stays); the rows after them stay."""
    end = next(
        (number for number, row in enumerate(candidates) if row.get("match") not in HELPFUL),
        len(candidates),
    )
    head = sorted(candidates[:end], key=lambda row: (row["match"] == "part", is_little_used(row)))
    return [*head, *candidates[end:]]


def _count(candidate: Candidate, field: str) -> int:
    value = candidate.get(field)
    return value if isinstance(value, int) else 0
