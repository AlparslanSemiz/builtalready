"""The model's name guesses in the local catalogs (no network: the exam's offline arm uses it too).
The frozen catalog first; a name that it does not hold at all is looked up in the fresh catalog
(newer and smaller repositories, same schema), so a tool stored locally is found by its name. The
fresh catalog also holds about 14,000 other names (older or newer) of catalog repositories: on the
recorded deep searches, an exact hit there replaced the catalog's own row in 17 of 98 name lists,
so the caller can leave it out (`fresh=False`)."""

import contextlib
import pathlib
import re
from collections.abc import Sequence

from builtalready.core.selection import ranking
from builtalready.infra.net import NotApplicable
from builtalready.sources.local.catalog import catalog_candidate, fresh_path, quoted, read_rows

NAME_QUERY = (  # model name guess: full "owner/name" or only the repo name (most starred first)
    "SELECT r.name, r.description, r.topics, r.brew, r.stars, r.license, r.language, r.pushed_at, "
    "r.archived FROM search JOIN repo r ON r.id = search.rowid WHERE search MATCH ? AND "
    "(lower(r.name) = ? OR (? AND lower(r.name) LIKE ? ESCAPE '\\')) "  # the index alone is loose
    "ORDER BY r.stars DESC LIMIT 10"
)
CLEARLY = 3  # times the stars of the next one
NAME_PATTERN = re.compile(r"[\w.-]+(?:/[\w.-]+)?")


def pick_name(rows: list, name: str, groups: Sequence[set[str]]) -> list[tuple]:
    """The repository row for a name guess. "owner/name" matches exactly. A bare name with one
    repository (or a need without terms) gives the most starred. With several (a name clash: cog,
    fabric) the row whose description overlaps the need most (`ranking.relevance`) wins; of
    two that overlap equally (two tools `pdfcompare`, both compare PDFs), one that is `CLEARLY`
    better known. Otherwise nothing is chosen: stars alone do not settle a name clash."""
    if "/" in name or len(rows) <= 1 or not groups:
        return rows[:1]
    scores = [
        ranking.relevance({"name": row[0], "text": " ".join(filter(None, row[:4]))}, groups)
        for row in rows
    ]
    best = max(scores)
    first, *others = [row for row, score in zip(rows, scores, strict=True) if score == best]
    known = [row[4] or 0 for row in others]  # stars; `rows` come sorted by them
    return [first] if best > 0 and (not others or first[4] >= CLEARLY * max(known) > 0) else []


def resolve_names(
    names: list[str],
    groups: Sequence[set[str]] = (),
    path: pathlib.Path | None = None,
    fresh: bool = True,
) -> list:
    """Repositories for the model's name guesses, only those found in the catalogs (no candidate
    is invented). "owner/name" matches exactly; a bare name gives the repository with that name,
    and on a name clash the term groups of the need pick the one whose description overlaps
    (`pick_name`). A name with a bad form is skipped. With a `path`, or without `fresh`, only one
    file is read."""
    found = []
    for guess in names:
        name = "-".join(guess.strip().lower().split())
        if not NAME_PATTERN.fullmatch(name):
            continue
        pattern = "%/" + re.sub(r"([\\%_])", r"\\\1", name)
        params = (f"name : {quoted(name)}", name, "/" not in name, pattern)
        rows = read_rows(path, NAME_QUERY, params) or (fresh and _fresh_rows(path, params)) or []
        for row in pick_name(rows, name, groups):
            candidate = catalog_candidate(row, len(found) + 1)
            if candidate and candidate["name"].lower() not in {
                seen["name"].lower() for seen in found
            }:
                found.append(candidate)
    return found


def _fresh_rows(path: pathlib.Path | None, params: tuple) -> list:
    """Rows of the fresh catalog (only with the default files; empty without the file)."""
    if path is not None:
        return []
    with contextlib.suppress(NotApplicable):
        return read_rows(fresh_path(), NAME_QUERY, params)
    return []
