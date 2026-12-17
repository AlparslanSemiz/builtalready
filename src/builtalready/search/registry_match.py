"""Registry matching of the search (the file in `BUILTALREADY_REGISTRY`): the
entries of your registry that match the query (the "In your registry" heading) and, after
the ranking, the "in registry" mark, the quality note and the display license of every
candidate. The order and the set of candidates do not change."""

from datetime import UTC, datetime
from typing import Any

from builtalready.core import render
from builtalready.core.packages import advisory_note, package_note
from builtalready.core.parsing import Candidate, matched, words
from builtalready.core.ranking import quality_notes, singular
from builtalready.sources import catalog, enrich, needs, registry, remote_search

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
    stopword = STOPWORDS | set(remote_search.dictionary()["filler"])
    phrases = [s for s in words(query) if s not in stopword and singular(s) not in stopword]
    if not phrases:
        return []
    threshold = (len(phrases) + 1) // 2
    return [
        _row(e)
        for e in data["tools"]
        if matched(phrases, f"{e['name']} {e['url']} {e['note']}".replace("-", " ")) >= threshold
    ]


def _row(tool: dict[str, str]) -> dict[str, str]:
    return {k: tool[k] for k in ("status", "name", "url", "note")}


def mark(data: registry.Registry, result: Result) -> None:
    """After the ranking, display only: "in_registry" (the registry match; for the first
    candidates that will be shown it also matches the new name when the old catalog name moved),
    the matching registry entries for the "In your registry" heading (only for the first
    `render.SHOWN` candidates), the license of the package record for an unclear license, and
    the quality note. Order and names do not change."""
    state = registry.record_state(data)
    row = {registry.key(e["url"]): _row(e) for e in data["tools"]}
    first = [a for a in result["candidates"][: render.SHOWN] if not _matching(a, state)]
    for a, new in enrich.moved_repos([a for a in first if a.get("catalog_stale")]):
        a["moved_to"] = new
    today, seen = datetime.now(UTC).date(), {m["url"] for m in result["registry_matches"]}
    for rank, a in enumerate(result["candidates"]):
        if a["license"] == "NOASSERTION" and a.get("package_license"):
            a["license"] = f"{a['package_license']} (package record)"
        notes = (
            quality_notes(a, today)
            + advisory_note(a)
            + package_note(a)
            + catalog.catalog_note(a)
            + needs.recipe_note(a)
        )
        a["quality_notes"] = ", ".join(
            notes + ([f"moved: {a['moved_to']}"] if a.get("moved_to") else [])
        )
        key = next(iter(_matching(a, state)), None)
        a["in_registry"] = state[key] if key else ""
        if key and rank < render.SHOWN and row[key]["url"] not in seen:
            result["registry_matches"].append(row[key])
            seen.add(row[key]["url"])


def _matching(a: Candidate, state: dict[str, str]) -> list[str]:
    """Keys of the candidate that are in the registry: name, link and (if it moved) new name."""
    new = [a["moved_to"].lower()] if a.get("moved_to") else []
    return [k for k in (a["name"].lower(), registry.key(a["url"]), *new) if k in state]
