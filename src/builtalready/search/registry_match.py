"""Registry matching of the search (the file in `BUILTALREADY_REGISTRY`): the
entries of your registry that match the query (the "In your registry" heading) and, after
the ranking, the "in registry" mark, the quality note and the display license of every
candidate. The order and the set of candidates do not change."""

from datetime import UTC, datetime
from typing import Any

from builtalready.core.install.packages import advisory_note, package_note
from builtalready.core.parsing import Candidate, matched, words
from builtalready.core.quality import quality_notes
from builtalready.core.selection.ranking import singular
from builtalready.core.texts import forge_home
from builtalready.core.view import render
from builtalready.sources import enrich, registry, remote_search
from builtalready.sources.local import catalog, needs

Result = dict[str, Any]  # output of `pipeline.scan`


# common words that do not count in a registry match (besides the filler of the dictionary):
# when "command" or "files" alone was enough, unrelated entries got into the heading
STOPWORDS = frozenset(
    {"command", "commands", "file", "files", "python", "cli", "app", "apps", "application"}
    | {"run", "runs", "make", "based", "written", "support", "supports", "data", "code"}
)


def find_in_registry(data: registry.Registry, query: str) -> list[dict[str, str]]:
    """Your own registry first: the tools, rejected ones too, whose name, url or note
    matches the query. Common words (`STOPWORDS` and the filler of the dictionary) do not count;
    if no meaningful word is left, nothing matches."""
    ignored = STOPWORDS | set(remote_search.dictionary()["filler"])
    terms = [word for word in words(query) if word not in ignored and singular(word) not in ignored]
    if not terms:
        return []
    threshold = (len(terms) + 1) // 2
    return [
        _row(entry)
        for entry in data["tools"]
        if matched(terms, f"{entry['name']} {entry['url']} {entry['note']}".replace("-", " "))
        >= threshold
    ]


def _row(tool: dict[str, str]) -> dict[str, str]:
    return {key: tool[key] for key in ("status", "name", "url", "note")}


def mark(data: registry.Registry, result: Result) -> None:
    """After the ranking, display only: "in_registry" (the registry match; for the first
    candidates that will be shown it also matches the new name when the old catalog name moved),
    the matching registry entries for the "In your registry" heading (only for the first
    `render.SHOWN` candidates), the license of the package record for an unclear license, and
    the quality note (with the mirror label and the forge `home` of `forge_home`). Order and
    names do not change."""
    state = registry.record_state(data)
    rows = {registry.key(entry["url"]): _row(entry) for entry in data["tools"]}
    first = [
        candidate
        for candidate in result["candidates"][: render.SHOWN]
        if not _matching(candidate, state)
    ]
    for candidate, new_name in enrich.moved_repos(
        [candidate for candidate in first if candidate.get("catalog_stale")]
    ):
        candidate["moved_to"] = new_name
    today, seen = datetime.now(UTC).date(), {row["url"] for row in result["registry_matches"]}
    for rank, candidate in enumerate(result["candidates"]):
        if candidate["license"] == "NOASSERTION" and candidate.get("package_license"):
            candidate["license"] = f"{candidate['package_license']} (package record)"
        notes = (
            quality_notes(candidate, today)
            + advisory_note(candidate)
            + package_note(candidate)
            + catalog.catalog_note(candidate)
            + needs.recipe_note(candidate)
            + forge_home.notes(candidate)
        )
        if address := forge_home.home(candidate):
            candidate["home"] = address
        candidate["quality_notes"] = ", ".join(
            notes + ([f"moved: {candidate['moved_to']}"] if candidate.get("moved_to") else [])
        )
        key = next(iter(_matching(candidate, state)), None)
        candidate["in_registry"] = state[key] if key else ""
        if key and rank < render.SHOWN and rows[key]["url"] not in seen:
            result["registry_matches"].append(rows[key])
            seen.add(rows[key]["url"])


def _matching(candidate: Candidate, state: dict[str, str]) -> list[str]:
    """Keys of the candidate that are in the registry: name, link and (if it moved) new name."""
    moved = [candidate["moved_to"].lower()] if candidate.get("moved_to") else []
    return [
        key
        for key in (candidate["name"].lower(), registry.key(candidate["url"]), *moved)
        if key in state
    ]
