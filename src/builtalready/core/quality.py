"""Signs of quality that need no model: maintenance, license and use (pure)."""

import re
from datetime import date

from builtalready.core.candidate import Candidate
from builtalready.core.releases import latest
from builtalready.core.texts import given_up, license_text

# the beginnings of the notes that are facts: who packages the tool (`brew_search.package_note`) and
# where it lives (`forge_home.notes`, a new name); every other note is a warning
FACTS = ("brew ", "mirror", "unofficial mirror", "lives at ", "moved: ", "dual-licensed")
DESCRIBED = "need texts: "  # who describes it (`needs.recipe_note`)
MANY_DOWNLOADS = 10_000  # a month
SHELL_AGE, SHELL_STARS = 90, 50  # days; `_is_a_shell`
OLD_RELEASE = 3  # years
VOUCHERS = 3  # packages that depend on it
TRIED_STARS, TRIED_DOWNLOADS = 100, 1000  # downloads a month
SHELL = "new and starred but without a release or package: look closely"
ONLY_DOWNLOADED = "many downloads but no dependents and hardly a star"
SUSPICIOUS = (SHELL, ONLY_DOWNLOADED)  # signs of use that somebody can buy or make by a script
SEPARATOR = re.compile(r", (?![^()]*\))")  # between two notes, not inside "(…, not checked)"


def last_date(candidate: Candidate) -> date | None:
    """Return the later of the last release and the last push, or None."""
    return latest(candidate.get("last_release"), candidate.get("last_push"))


def _use_counts(candidate: Candidate) -> tuple[object, ...]:
    """Downloads of a month, dependents, and downloads in total: crates.io gives only those."""
    fields = ("monthly_downloads", "dependents", "total_downloads")
    return tuple(candidate.get(field) for field in fields)


def is_usage_unread(candidate: Candidate) -> bool:
    """Tell whether the package facts could not be read and no other source gave a count: then
    nobody knows whether the tool is used, which is not the same as "not used"."""
    return bool(candidate.get("usage_unread")) and not any(
        isinstance(count, int) for count in _use_counts(candidate)
    )


def is_use_unknown(candidate: Candidate) -> bool:
    """Tell whether a tool with few stars may be unused, but nobody could look: its use is unread
    and nobody lists it. No warning about the tool (`quality_notes`), yet no plain "use" either."""
    return _has_few_stars(candidate) and is_usage_unread(candidate) and not is_listed(candidate)


def _has_few_stars(candidate: Candidate) -> bool:
    stars = candidate.get("stars")
    return isinstance(stars, int) and stars < 20


def _is_a_shell(candidate: Candidate, today: date) -> bool:
    """Tell whether a repository of a few weeks has many stars and nothing that somebody could have
    tried: bought stars look like that, and so do lures for malware."""
    created = latest(candidate.get("created"))
    stars = candidate.get("stars")
    return (
        created is not None
        and (today - created).days < SHELL_AGE
        and isinstance(stars, int)
        and stars >= SHELL_STARS
        and latest(candidate.get("last_release")) is None
        and not candidate.get("packages")
        and not is_listed(candidate)
        and not is_usage_unread(candidate)
    )


def _is_only_downloaded(candidate: Candidate) -> bool:
    """Tell whether nothing but downloads speaks for the tool: scripts can make those."""
    downloads = candidate.get("monthly_downloads")
    return (
        isinstance(downloads, int)
        and downloads >= MANY_DOWNLOADS
        and candidate.get("dependents") == 0
        and _has_few_stars(candidate)
        and not is_listed(candidate)
    )


def _is_restricted(license_: object) -> bool:
    """Tell whether the license forbids some uses, most often to offer the tool as a service."""
    return str(license_ or "").split(" (")[0] in license_text.RESTRICTED


def is_listed(candidate: Candidate) -> bool:
    """Tell whether somebody else names or packages the tool: a curated list, a Homebrew formula,
    another packager or a text about needs. `selection.use_order` counts these signs too."""
    packages = candidate.get("packages") or ()
    return (
        any((candidate.get(field) or 0) > 0 for field in ("awesome", "listed_in", "brew_installs"))
        or bool(candidate.get("packaged_in"))
        or bool(candidate.get("recipes"))
        or any(package.get("confirmed_by") == "homebrew" for package in packages)
    )


# "no sign of use" (under 20 stars, no use at all) is a warning about the tool, printed in its row
# and counted by `is_neglected`. `selection.use_order.is_little_used` asks something else, only to
# order a quick search: under 50 stars with less use than its floors. It moves a row down silently.
def quality_notes(candidate: Candidate, today: date) -> list[str]:
    """Return notes that push a candidate down without eliminating it: archived, given up by its own
    words (`texts.given_up`), no update for 2 years, no or unclear license, no sign of use (under 20
    stars, no downloads or dependents, not `is_listed`; not if its use is unread), a retired latest
    version (Hex) or a discontinued package (pub.dev).

    A new note changes the order too: each one costs `ranking.NOTE_PENALTY` points. Add it to
    `NEGLECTED` only if it means that nobody uses or maintains the tool."""
    last = last_date(candidate)
    counted = any(isinstance(count, int) and count > 0 for count in _use_counts(candidate))
    is_used = counted or is_listed(candidate)
    is_unused = _has_few_stars(candidate) and not (is_used or is_usage_unread(candidate))
    no_license, in_readme = candidate.get("license") == "none", candidate.get("readme_license")
    checks = [
        ("archived", bool(candidate.get("archived"))),
        ("given up by the project", is_given_up(candidate)),
        ("no update for 2 years", last is not None and (today - last).days > 2 * 365),
        ("no source repository found", _is_only_an_app(candidate)),
        # GitHub did not detect one; that does not mean there is none
        ("no license detected", no_license and not in_readme),
        (f"no license file (the README says {in_readme})", no_license and bool(in_readme)),
        ("unclear license", candidate.get("license") == "NOASSERTION"),
        ("not an open-source license", _is_restricted(candidate.get("license"))),
        ("no sign of use", is_unused),
        (SHELL, _is_a_shell(candidate, today)),
        (ONLY_DOWNLOADED, _is_only_downloaded(candidate)),
        ("the latest version is retired", candidate.get("package_status") == "retired"),
        ("the package is discontinued", candidate.get("package_status") == "discontinued"),
        ("its authors deprecated the package", candidate.get("package_status") == "withdrawn"),
        ("deprecated in Homebrew", candidate.get("package_status") == "deprecated"),
        ("unmaintained (RustSec notice)", candidate.get("package_status") == "unmaintained"),
    ]
    return [note for note, applies in checks if applies]


def old_release(candidate: Candidate, today: date) -> list[str]:
    """A note on a tool that is still worked on but was not released for years: what an installer
    gets is that old (broken-link-checker). It does not change the order."""
    released, last = latest(candidate.get("last_release")), last_date(candidate)
    if not released or not last or (today - last).days > 2 * 365:
        return []  # "no update for 2 years" says it already
    years = (today - released).days // 365
    return [f"last release {years} years ago"] if years >= OLD_RELEASE else []


def split_notes(candidate: Candidate) -> tuple[list[str], list[str]]:
    """Return (facts, warnings) of the joined `quality_notes`. Who describes the tool (`recipes`)
    is worded anew, without the curated lists if their number (`listed_in`) is shown anyway."""
    recipes, listed = candidate.get("recipes") or [], candidate.get("listed_in")
    notes = [note for note in SEPARATOR.split(str(candidate.get("quality_notes") or "")) if note]
    facts = [note for note in notes if note.startswith(FACTS)]
    # "need texts: awesome, debian" holds the separator itself: its other parts are in `recipes`
    warnings = [
        note for note in notes if not note.startswith((*FACTS, DESCRIBED)) and note not in recipes
    ]
    described = [name for name in recipes if not (listed and name == "awesome")]
    return facts + ([f"also described by {', '.join(described)}"] if described else []), warnings


NEGLECTED = {
    "archived",
    "given up by the project",
    "no update for 2 years",
    "no sign of use",
    "its authors deprecated the package",
    "unmaintained (RustSec notice)",
}


def _is_only_an_app(candidate: Candidate) -> bool:
    """A Homebrew cask without a repository: often a vendor's closed app."""
    return candidate.get("packaged_in") == ["brew cask"] and "/" not in candidate["name"]


def is_given_up(candidate: Candidate) -> bool:
    """Does the project itself say so, in its description or at the top of its README?"""
    description = str(candidate.get("description") or "")
    return bool(candidate.get("given_up")) or given_up.says_so(description)


def is_vouched_for(candidate: Candidate) -> bool:
    """Tell whether somebody else relies on the tool or names it: harder to make than stars and
    downloads."""
    return is_listed(candidate) or (candidate.get("dependents") or 0) >= VOUCHERS


def is_tried(candidate: Candidate) -> bool:
    """Tell whether enough people use the tool that a "use" does not make you the first one."""
    stars, downloads = candidate.get("stars"), candidate.get("monthly_downloads") or 0
    return (
        is_vouched_for(candidate)
        or (isinstance(stars, int) and stars >= TRIED_STARS)
        or (downloads >= TRIED_DOWNLOADS and candidate.get("dependents") != 0)
    )


def is_neglected(candidate: Candidate, today: date) -> bool:
    """Tell whether nobody seems to use or maintain the tool (licenses are another matter)."""
    return not NEGLECTED.isdisjoint(quality_notes(candidate, today))


LISTED_STARS = 50  # from here on a place in several lists is a sign of its own


def is_established(candidate: Candidate, today: date) -> bool:
    """Tell whether many people rely on the tool and it is maintained: one strong sign is enough."""
    signs = {"stars": 1000, "monthly_downloads": 20_000, "dependents": 100, "awesome": 3}
    stars = candidate.get("stars")
    if isinstance(stars, int) and stars < LISTED_STARS:
        del signs["awesome"]  # who has few stars may have written the entries
    measures = ((candidate.get(field), least) for field, least in signs.items())
    return not is_neglected(candidate, today) and any(
        isinstance(measure, int) and measure >= least for measure, least in measures
    )
