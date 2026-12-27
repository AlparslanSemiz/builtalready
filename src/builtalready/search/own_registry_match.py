"""Registry matching of the search (the file in `BUILTALREADY_REGISTRY`): the
entries of your registry that match the query (the "In your registry" heading) and, after
the ranking, the "in registry" mark, the quality note and the display license of every
candidate. The order and the set of candidates do not change."""

from datetime import UTC, date, datetime
from typing import Any

from builtalready.core.candidate import Candidate
from builtalready.core.install.brew_search import advisory_note, package_note
from builtalready.core.judgment import github_facts
from builtalready.core.need import query_conditions, search_terms
from builtalready.core.need.search_terms import singular
from builtalready.core.output_types import RegistryMatch
from builtalready.core.quality import quality_notes
from builtalready.core.result import TABLE_ROWS, Result
from builtalready.core.selection import use_order
from builtalready.core.texts import forge_home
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
    excluded = _excluded(result)
    _, language = search_terms.parse_terms(result.get("query", ""), remote_search.dictionary())
    seen = {row["url"] for row in result["registry_matches"]}
    own = own_registry.own_path()  # `result["defaults"]` is not there yet
    whose = " (in the project's registry)" if own and own[1] else ""
    for rank, candidate in enumerate(result["candidates"]):
        if named := _package_license(candidate):
            candidate["license"] = named + github_facts.PACKAGE_RECORD
        _add_notes(candidate, today)
        _warn_of_topics(candidate, excluded)
        if candidate.get("match") == "yes" and use_order.is_other_language(candidate, language):
            _note(
                candidate, [f"written in {candidate.get('language')} (the need names {language})"]
            )
        key = next(iter(_matching(candidate, state)), None)
        candidate["in_registry"] = f"{state[key]}{whose}" if key else ""
        if key and rank < TABLE_ROWS and rows[key]["url"] not in seen:
            result["registry_matches"].append(rows[key])
            seen.add(rows[key]["url"])


def _excluded(result: Result) -> set[str]:
    """The things that the need excludes, for a search whose judge did not look at them."""
    if (result.get("judge") or {}).get("verdict"):
        return set()
    stated = [
        condition["text"]
        for condition in (result.get("spec") or {}).get("must_not", [])
        if condition.get("origin") != "assumed"
    ]
    return query_conditions.excluded_names(
        [*stated, *query_conditions.refused_words(result.get("query", ""))]
    )


def _warn_of_topics(candidate: Candidate, excluded: set[str]) -> None:
    """A tool can be tagged with what the need excludes (asynq: `redis`): a reason to look."""
    tagged = excluded & {str(topic).lower() for topic in candidate.get("topics") or []}
    _note(candidate, [f"its topics name what you exclude: {topic}" for topic in sorted(tagged)])


def _note(candidate: Candidate, notes: list[str]) -> None:
    candidate["quality_notes"] = ", ".join(
        note for note in (candidate.get("quality_notes"), *notes) if note
    )


def _package_license(candidate: Candidate) -> str:
    """The license that a confirmed package states, where GitHub names none or an unclear one (a
    monorepo states the license in the manifest of each package), or where the package offers a
    choice with GitHub's one in it. Else empty: neither an unproven package, nor a part of the
    repository (`hogql-parser` of PostHog), nor one that the project has left (convoy changed its
    license since) speaks for the tool."""
    packages = candidate.get("packages") or []
    if not any(
        package["confirmed_by"] and "outdated" not in package and "one_of_several" not in package
        for package in packages
    ):
        return ""
    unclear = candidate["license"] in ("NOASSERTION", "none")
    named = candidate.get("package_license") or ""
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
