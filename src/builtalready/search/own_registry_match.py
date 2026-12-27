"""Registry matching of the search (the file in `BUILTALREADY_REGISTRY`): the
entries of your registry that match the query (the "In your registry" heading) and, after
the ranking, the "in registry" mark, the quality note and the display license of every
candidate. The order and the set of candidates do not change."""

from datetime import UTC, date, datetime
from typing import Any

from builtalready.core.candidate import Candidate, by_name
from builtalready.core.install import ownership
from builtalready.core.install.brew_search import advisory_note, package_note
from builtalready.core.judgment import github_facts
from builtalready.core.need import language_words, search_terms
from builtalready.core.need.search_terms import singular
from builtalready.core.output_types import RegistryMatch
from builtalready.core.quality import old_release, quality_notes
from builtalready.core.result import TABLE_ROWS, Result
from builtalready.core.selection import exclusions, use_order
from builtalready.core.texts import forge_home, package_records
from builtalready.core.view import render
from builtalready.core.word_match import matched, words
from builtalready.sources import enrich, own_registry, remote_search
from builtalready.sources.local import catalog, needs

# common words that do not count in a registry match (besides the filler of the dictionary):
# when "command" or "files" alone was enough, unrelated entries got into the heading
STOPWORDS = frozenset(
    {"command", "commands", "file", "files", "python", "cli", "app", "apps", "application"}
    | {"run", "runs", "make", "based", "written", "support", "supports", "data", "code"}
)


def find_in_registry(data: own_registry.Registry, query: str) -> list[RegistryMatch]:
    """Your own registry first: the tools, rejected ones too, whose name, url or note
    matches the query. Common words (`STOPWORDS` and the filler of the dictionary) do not count;
    if no meaningful word is left, nothing matches."""
    ignored = STOPWORDS | set(remote_search.dictionary()["filler"])
    terms = [word for word in words(query) if word not in ignored and singular(word) not in ignored]
    if not terms:
        return []
    threshold = (len(terms) + 1) // 2
    found = [
        _row(entry)
        for entry in data["tools"]
        if matched(terms, f"{entry['name']} {entry['url']} {entry['note']}".replace("-", " "))
        >= threshold
    ]
    return found[: own_registry.matches_max()]


def _row(tool: dict[str, Any]) -> RegistryMatch:
    return {
        "status": tool["status"],
        "name": tool["name"],
        "url": tool["url"],
        "note": tool["note"],
    }


NAMES_NO_LICENSE = github_facts.UNKNOWN_LICENSE | {"unknown", "non-standard"}


def mark(data: own_registry.Registry, result: Result) -> None:
    """After the ranking, display only: "in_registry" (the registry match; for the first
    candidates that will be shown it also matches the new name when the old catalog name moved),
    the matching registry entries for the "In your registry" heading (only for the first
    `TABLE_ROWS` candidates), the license of the package record for an unclear license, and
    the quality note (with the mirror label and the forge `home` of `forge_home`). Order and
    names do not change."""
    state = own_registry.record_state(data)
    rows = {own_registry.key(entry["url"]): _row(entry) for entry in data["tools"]}
    _note_moves(result["candidates"][:TABLE_ROWS], state)
    today = datetime.now(UTC).date()
    excluded = exclusions.excluded(result)
    _, language = search_terms.parse_terms(result.get("query", ""), remote_search.dictionary())
    if language in excluded or language_words.is_of_a_client(result.get("query", ""), language):
        language = None
    seen = {row["url"] for row in result["registry_matches"]}
    own = own_registry.own_path()  # `result["defaults"]` is not there yet
    whose = " (in the project's registry)" if own and own[1] else ""
    for rank, candidate in enumerate(result["candidates"]):
        if named := _package_license(candidate):
            candidate["license"] = named + github_facts.PACKAGE_RECORD
        _add_notes(candidate, today)
        _note(candidate, exclusions.warnings(candidate, excluded))
        _note(candidate, [*ownership.young(candidate, today), *_old_release(candidate, today)])
        _note(candidate, _found_out(candidate))
        if candidate.get("match") in use_order.HELPFUL and use_order.is_other_language(
            candidate, language
        ):
            written = candidate.get("language")
            what = (
                f"written in {written}" if written else f"a package of {candidate.get('ecosystem')}"
            )
            _note(candidate, [f"{what} (the need names {language})"])
        key = next(iter(_matching(candidate, state)), None)
        candidate["in_registry"] = f"{state[key]}{whose}" if key else ""
        if key and rank < TABLE_ROWS and rows[key]["url"] not in seen:
            result["registry_matches"].append(rows[key])
            seen.add(rows[key]["url"])


def _note(candidate: Candidate, notes: list[str]) -> None:
    candidate["quality_notes"] = ", ".join(
        note for note in (candidate.get("quality_notes"), *notes) if note
    )


def _old_release(candidate: Candidate, today: date) -> list[str]:
    """`old_release`, but only by the date of a proven package: that of a side package
    (@openstatus/react) says nothing, and many projects stopped to write GitHub releases."""
    packages = candidate.get("packages") or []
    is_proven = any(package["confirmed_by"] for package in packages)
    if not is_proven or "counted for" in render.usage(candidate):
        return []
    return old_release(candidate, today)


ODD_LICENSE = "the license file of the repository has terms of its own: read it"


def _found_out(candidate: Candidate) -> list[str]:
    """What the reads for the package names brought to light about the project."""
    elsewhere = candidate.get("continued_at")
    notes = {
        "its README may warn that a package with its name is not its own": "copy_warning",
        f"continued at {elsewhere}": "continued_at",
        "in maintenance mode by its README": "in_maintenance",
        "no GitHub repository known": "only_package",
        "its README asks for a commercial license": "is_sold",
        "its README forbids commercial use of it or of a part": "no_commerce",
        "dual-licensed: its README names a second license to choose": "is_dual",
        "its model weights have a license of their own": "weights_license",
    }
    found = [note for note, field in notes.items() if by_name(candidate).get(field)]
    if newer := candidate.get("newer_version"):
        found.append(f"the release that an installer takes is deprecated: its authors name {newer}")
    if candidate.get("odd_license") and candidate["license"].endswith(github_facts.PACKAGE_RECORD):
        found.append(
            ODD_LICENSE
        )  # fastapi-limiter: Apache-2.0 on PyPI, a new one in the repository
    return found


def _package_license(candidate: Candidate) -> str:
    """The license that a confirmed package states, where GitHub names none or an unclear one (a
    monorepo states the license in the manifest of each package), or where the package offers a
    choice with GitHub's one in it. Else empty: neither an unproven package, nor a part of the
    repository (`hogql-parser` of PostHog), nor one that the project has left (convoy changed its
    license since) speaks for the tool."""
    packages = candidate.get("packages") or []
    if not any(
        package["confirmed_by"]
        and "outdated" not in package
        # `@ariakit/react` speaks for ariakit
        and not (
            "one_of_several" in package
            and ownership.is_other_name(package["name"], candidate["name"])
        )
        for package in packages
    ):
        return ""
    unclear = candidate["license"] in ("NOASSERTION", "none")
    named = candidate.get("package_license") or ""
    if named == package_records.CUSTOM or not package_records.is_license_name(named):
        return ""  # "SEE LICENSE IN README.md": as unclear as what GitHub says
    if candidate["license"] in named.split(" OR ")[:9] and " OR " in named:
        return named  # GitHub shows one file of a project that lets you choose (clap)
    # "UNKNOWN" and "Other" say no more than GitHub does, and would hide the warning
    return named if unclear and named.casefold() not in NAMES_NO_LICENSE else ""


def _note_moves(shown: list[Candidate], state: dict[str, str]) -> None:
    """`moved_to` for the shown candidates that have stale catalog data and do not match the
    registry by their old name."""
    stale = [
        candidate
        for candidate in shown
        if not _matching(candidate, state) and candidate.get("catalog_stale")
    ]
    for candidate, new_name in enrich.moved_repos(stale):
        candidate["moved_to"] = new_name


def _known_notes(candidate: Candidate, today: date) -> list[str]:
    """The quality notes without "no sign of use" for a lower row whose use nobody looked up."""
    unasked = "usage_unread" not in candidate and not candidate.get("packages")
    notes = quality_notes(candidate, today)
    return [note for note in notes if not (unasked and note == "no sign of use")]


def _add_notes(candidate: Candidate, today: date) -> None:
    """`quality_notes` (and `home`, for a tool that lives on another forge)."""
    notes = (
        _known_notes(candidate, today)
        + advisory_note(candidate)
        + package_note(candidate)
        + catalog.catalog_note(candidate)
        + needs.recipe_note(candidate)
        + forge_home.notes(candidate)
    )
    if address := forge_home.home(candidate):
        candidate["home"] = address
    if moved_to := candidate.get("moved_to"):
        notes = [*notes, f"moved: {moved_to}"]
    candidate["quality_notes"] = ", ".join(notes)


def _matching(candidate: Candidate, state: dict[str, str]) -> list[str]:
    """Keys of the candidate that are in the registry: name, link and (if it moved) new name."""
    moved = [moved_to.lower()] if (moved_to := candidate.get("moved_to")) else []
    return [
        key
        for key in (candidate["name"].lower(), own_registry.key(candidate["url"]), *moved)
        if key in state
    ]
