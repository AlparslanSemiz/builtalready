"""The last order of a quick search (pure): among the tools that do the job, and among those that
do a part, a repository that hardly anybody uses stands after the others.

Registry searches bring in packages with a few stars whose small download counts come from mirrors
and robots; the relevance check reads only names and descriptions, so they could stand between
tools that thousands use. Measured on 207 recorded quick searches: no accepted tool left the top 3,
none lost its first place, and the mean reciprocal rank went from 0.904 to 0.905. `yes` stays
before `part`, and unknown stars ("?": a package without a repository, another forge) are no
penalty. Only the order changes; the row's own stars and usage show why it stands lower."""

from datetime import date

from builtalready.core.candidate import Candidate
from builtalready.core.selection.ranking import is_dead

HELPFUL = ("yes", "part")  # `match` values of the relevance check that help
# Not the "no sign of use" warning of `quality.quality_notes` (under 20 stars and no use at all, a
# note about the tool): this wider test only orders the rows of a quick search and prints nothing.
STARS = 50  # a known number below this, without another sign, is little use
# repositories that depend on it: one or two are often the owner's own (a second package, a demo)
DEPENDENTS = 3
DOWNLOADS = 10_000  # monthly downloads that count as use
# the same for a crate: robots download a new crate less often than an npm or PyPI package (3,724 a
# month for an npm package with 3 stars)
CRATE_DOWNLOADS = 3_000


def is_little_used(candidate: Candidate) -> bool:
    """Tell whether a repository has a known number of stars under `STARS` and no other sign of
    use: enough monthly downloads or dependents, a list, a Homebrew formula or a need text.
    The crate floor applies to a crate's row even when its larger download count came from npm or
    PyPI (`package_names` keeps the larger number); that errs on the side of "used"."""
    stars = _number(candidate.get("stars"))
    if stars is None or stars >= STARS:
        return False
    least = CRATE_DOWNLOADS if candidate.get("ecosystem") == "cargo" else DOWNLOADS
    brewed = any(
        package.get("confirmed_by") == "homebrew" for package in candidate.get("packages") or ()
    )
    signs = (
        _count(candidate, "monthly_downloads") >= least,
        _count(candidate, "dependents") >= DEPENDENTS,
        _count(candidate, "awesome") > 0,
        _count(candidate, "listed_in") > 0,
        _count(candidate, "brew_installs") > 0 or bool(candidate.get("packaged_in")) or brewed,
        bool(candidate.get("recipes")),
    )
    return not any(signs)


def little_used_last(candidates: list[Candidate], today: date) -> list[Candidate]:
    """The leading rows that the relevance check marked as helpful, little-used ones last inside
    `yes` and inside `part` (stable: otherwise the order stays); the rows after them stay. A dead
    row (`ranking.is_dead`) keeps its place, so the live rows ahead of it stay as many as
    `ranking.demote_dead` left there."""
    end = next(
        (number for number, row in enumerate(candidates) if row.get("match") not in HELPFUL),
        len(candidates),
    )
    head, rest = candidates[:end], candidates[end:]
    dead = [is_dead(row, today) for row in head]
    live = [row for row, gone in zip(head, dead, strict=True) if not gone]
    live.sort(key=lambda row: (row.get("match") == "part", is_little_used(row)))
    reordered = iter(live)
    return [row if gone else next(reordered) for row, gone in zip(head, dead, strict=True)] + rest


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _count(candidate: Candidate, field: str) -> int:
    return _number(candidate.get(field)) or 0
