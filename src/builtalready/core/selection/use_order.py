"""The last order of a quick search (pure): among the tools that do the job, and among those that
do a part, a repository that hardly anybody uses stands after the others, and before both groups of
the little-used ones a tool of another language than the need names. Behind the well-used ones
stands also a tool that names what the need excludes (`exclusions`).

Registry searches bring in packages with a few stars whose small download counts come from mirrors
and robots; the relevance check reads only names and descriptions, so they could stand between
tools that thousands use. Measured on 207 recorded quick searches: no accepted tool left the top 3,
none lost its first place, and the mean reciprocal rank went from 0.904 to 0.905. `yes` stays
before `part`, and unknown stars ("?": another forge) are no penalty by
themselves. Only the order changes; the row's own stars and usage show why it stands lower."""

from datetime import date

from builtalready.core.candidate import Candidate
from builtalready.core.install.registries import OF_LANGUAGE
from builtalready.core.need import language_filter
from builtalready.core.quality import is_listed, is_usage_unread
from builtalready.core.selection import exclusions
from builtalready.core.selection.ranking import is_dead

HELPFUL = ("yes", "part")  # `match` values of the relevance check that help
# Not the "no sign of use" warning of `quality.quality_notes` (under 20 stars and no use at all, a
# note about the tool): this wider test only orders the rows of a quick search and prints nothing.
STARS = 50  # a known number below this, without another sign, is little use
WELL_KNOWN = 5000  # stars
MUCH_USED = 1_000_000  # downloads a month
KEPT = 3  # first rows that stars alone do not change
# repositories that depend on it: one or two are often the owner's own (a second package, a demo)
NAMESAKE = 20  # times the stars of a repository with the same name
DEPENDENTS = 3
DOWNLOADS = 10_000  # monthly downloads that count as use
# the same for a crate: robots download a new crate less often than an npm or PyPI package (3,724 a
# month for an npm package with 3 stars)
CRATE_DOWNLOADS = 3_000


def is_little_used(candidate: Candidate) -> bool:
    """Tell whether a repository has a known number of stars under `STARS` and no other sign of
    use: enough monthly downloads or dependents, or somebody else names it (`quality.is_listed`).
    The crate floor applies to a crate's row even when its larger download count came from npm or
    PyPI (`package_names` keeps the larger number); that errs on the side of "used", as does a
    row whose use could not be read."""
    stars = _number(candidate.get("stars"))
    is_only_a_package = stars is None and bool(candidate.get("package"))
    if not is_only_a_package and (stars is None or stars >= STARS):
        return False
    least = CRATE_DOWNLOADS if candidate.get("ecosystem") == "cargo" else DOWNLOADS
    is_used = (
        _count(candidate, "monthly_downloads") >= least
        or _count(candidate, "dependents") >= DEPENDENTS
    )
    return not (is_used or is_listed(candidate) or is_usage_unread(candidate))


def is_other_language(candidate: Candidate, language: str | None) -> bool:
    """Tell whether the need names a language and the tool is neither written in it nor published
    in its registry: for a Python need `polars` (Rust, on PyPI) fits, an npm package does not. An
    unknown language is no penalty."""
    names = {name.lower(): system for name, system in OF_LANGUAGE.items()}
    written = str(candidate.get("language") or "?").lower()
    if written == "?" and "/" not in str(candidate["name"]):  # a crate without a repository
        written = next(
            (name for name, system in names.items() if system == candidate.get("ecosystem")), "?"
        )
    if not language or language not in names or written == "?":
        return False
    systems = {str(package["manager"]) for package in candidate.get("packages") or []}
    systems.add(str(candidate.get("ecosystem")))
    return written not in language_filter.kept(language) and names[language] not in systems


def is_namesake(candidate: Candidate, rows: list[Candidate]) -> bool:
    """Has another repository the same name and many times the stars? Then this one is a copy or
    something else (a new `x/meilisearch` beside meilisearch/meilisearch)."""
    stars, own = candidate.get("stars"), candidate["name"].rsplit("/", 1)[-1].lower()
    return isinstance(stars, int) and any(
        row["name"].rsplit("/", 1)[-1].lower() == own
        and isinstance(more := row.get("stars"), int)
        and more >= NAMESAKE * max(stars, 1)
        for row in rows
    )


def little_used_last(
    candidates: list[Candidate],
    today: date,
    language: str | None = None,
    excluded: frozenset[str] = frozenset(),
) -> list[Candidate]:
    """The leading rows that the relevance check marked as helpful, those of another `language`
    (`is_other_language`) and then little-used ones last inside `yes` and inside `part` (stable:
    otherwise the order stays); the rows after them stay. A dead
    row (`ranking.is_dead`) keeps its place, so the live rows ahead of it stay as many as
    `ranking.demote_dead` left there."""
    end = next(
        (number for number, row in enumerate(candidates) if row.get("match") not in HELPFUL),
        len(candidates),
    )
    head, rest = candidates[:end], candidates[end:]
    dead = [is_dead(row, today) for row in head]
    live = [row for row, gone in zip(head, dead, strict=True) if not gone]
    namesakes = {row["name"] for row in live if is_namesake(row, live)}
    live.sort(
        key=lambda row: (
            row.get("match") == "part",
            is_little_used(row),
            row["name"] in namesakes,
            is_other_language(row, language),
            exclusions.counts_against(row, excluded),
        )
    )
    reordered = iter(_well_known_up(live, language, excluded))
    return [row if gone else next(reordered) for row, gone in zip(head, dead, strict=True)] + rest


def _well_known_up(
    rows: list[Candidate], language: str | None, excluded: frozenset[str]
) -> list[Candidate]:
    """After the first `KEPT` rows: the well-known tools that do the job before the other ones that
    do, so that none of them falls out of the rows that are shown (czkawka, 36,000 stars, stood
    13th behind tools with 70). One in another language than the need names, or that
    names what it excludes, stays last."""

    def is_known(row: Candidate) -> bool:
        stars = _number(row.get("stars")) or 0
        is_wrong = is_other_language(row, language) or exclusions.counts_against(row, excluded)
        is_used = _count(row, "monthly_downloads") >= MUCH_USED  # vite-imagetools: 1,000 stars
        return (stars >= WELL_KNOWN or is_used) and not is_wrong

    helpful = [row for row in rows if row.get("match") == "yes"]
    others = rows[len(helpful) :]
    tail = sorted(helpful[KEPT:], key=lambda row: not is_known(row))
    return [*helpful[:KEPT], *tail, *others]


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _count(candidate: Candidate, field: str) -> int:
    return _number(candidate.get(field)) or 0
