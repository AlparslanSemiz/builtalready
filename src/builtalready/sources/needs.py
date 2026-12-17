"""Need-text source: descriptions written by other people (entries and sections of the hub index,
definition and example sentences of tldr-pages, long Debian package descriptions) in a local SQLite
FTS5 file, fused with the catalog candidates. No model, no network at query time. Each source has
its own list (bm25 * log10(stars + 10), first `DEEP`); these and the catalog list merge by RRF (k =
10) and the first `CATALOG_MAX` candidates return (measured: one table for all texts leans on the
long documents, separate lists work well). The file lives outside the repository
(`paths.FILES["needs"]`; `builtalready.builders.needs_builder` builds it); if it is missing or
broken, the catalog runs alone and a note says so. Read-only; terms are quoted FTS5 strings."""

import contextlib
import pathlib
import sqlite3
from collections.abc import Iterator

from builtalready.core import parsing, ranking
from builtalready.infra import paths
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search
from builtalready.sources.catalog import (
    CATALOG_MAX,
    QUERY,
    catalog_candidate,
    catalog_path,
    fts_expression,
)
from builtalready.sources.catalog import scan_catalog as only_catalog

ATTRIBUTION = (
    "awesome lists and the hub index (license per list, hubs.toml; awesome.ecosyste.ms and Stack "
    "Exchange CC BY-SA 4.0), tldr-pages (CC BY 4.0), Debian package descriptions (package licenses)"
)
SOURCES = ("awesome", "tldr", "debian")
DEEP = 50  # list depth per source (also for the catalog list); the measured value
NOTE_KEY = (
    "need-texts/file"  # "/": not counted as unavailable in the measurement, shown in the table
)
RECIPE = (  # per source: bm25 * log stars (the star weight is needed: measured), language filter
    "SELECT m.catalog_id, m.name FROM recipe JOIN text m ON m.id = recipe.rowid "
    "WHERE recipe MATCH ? AND m.source = ? AND (? IS NULL OR lower(m.language) = ?) "
    "ORDER BY bm25(recipe) * log10(m.stars + 10) LIMIT ?"
)
CATALOG_ROW = QUERY.partition(" FROM ")[0] + " FROM repo r WHERE r.id = ?"  # same columns
TEXTS = "SELECT source, text FROM text WHERE name = ? ORDER BY source"


def needs_path() -> pathlib.Path:
    """The need text file."""
    return paths.FILES["needs"].path()


@contextlib.contextmanager
def _connect(path: pathlib.Path, catalog: pathlib.Path) -> Iterator[sqlite3.Connection]:
    """Open the need file read-only and attach the catalog read-only (`k`). A missing or broken
    file raises `NotApplicable`."""
    for name, file in (("need texts", path), ("catalog", catalog)):
        if not file.is_file():
            raise NotApplicable(f"{name} file is not on this machine ({file})")
    try:
        with contextlib.closing(
            sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        ) as b:
            b.execute("ATTACH DATABASE ? AS k", (f"{catalog.resolve().as_uri()}?mode=ro",))
            yield b
    except sqlite3.Error as error:  # a SQLite message can carry text of the file: class name only
        reason = type(error).__name__
        raise NotApplicable(
            f"broken need texts: rebuild them (builtalready build-needs; {reason})"
        ) from error


def _lists(
    b: sqlite3.Connection, expression: str, language: str | None
) -> tuple[dict, list[list[str]]]:
    """The catalog list and the recipe list of each source (lower-case names), and a map from name
    to catalog row or catalog id."""
    rows: dict[str, tuple | int] = {}
    catalog = [
        s for s in b.execute(QUERY, (expression, language, language, DEEP)) if isinstance(s[0], str)
    ]
    lists = [[s[0].lower() for s in catalog]]
    rows.update((s[0].lower(), s) for s in catalog)
    for source in SOURCES:  # a row of the wrong type (a broken or edited file) is dropped
        found = [
            (k, name)
            for k, name in b.execute(RECIPE, (expression, source, language, language, DEEP))
            if isinstance(k, int) and isinstance(name, str)
        ]
        lists.append([name.lower() for _, name in found])
        for identity, name in found:
            rows.setdefault(name.lower(), identity)
    return rows, lists


def _candidate(
    b: sqlite3.Connection, row: tuple | int, rank: int, recipe: list[str]
) -> dict | None:
    """Candidate of the fused order, from the catalog row (`catalog_candidate`); if it came from a
    recipe list, its row is read by id. The recipe text counts for relevance and `recipes` says in
    which recipe sources it was found."""
    record = b.execute(CATALOG_ROW, (row,)).fetchone() if isinstance(row, int) else row
    candidate = catalog_candidate(record, rank) if record else None
    if candidate and recipe:
        texts = b.execute(TEXTS, (candidate["name"],)).fetchall()
        extra = " ".join(
            m[: parsing.DESCRIPTION_MAX] for k, m in texts if k in recipe and isinstance(m, str)
        )
        candidate |= {"text": f"{candidate['text']} {extra}".strip(), "recipes": recipe}
    return candidate


def search_needs(
    groups: list[set[str]],
    language: str | None,
    path: pathlib.Path | None = None,
    catalog: pathlib.Path | None = None,
) -> list:
    """RRF of the catalog and recipe lists: the first `CATALOG_MAX` candidates. A missing or broken
    file raises `NotApplicable`."""
    expression = fts_expression(groups)
    with _connect(path or needs_path(), catalog or catalog_path()) as b:
        if not expression:
            return []
        rows, lists = _lists(b, expression, language)
        candidates = []
        for rank, name in enumerate(ranking.rrf_order(lists), 1):
            recipe = [k for k, list_ in zip(SOURCES, lists[1:], strict=True) if name in list_]
            if candidate := _candidate(b, rows[name], rank, recipe):
                candidates.append(candidate)
            if len(candidates) == CATALOG_MAX:
                break
    return candidates


def scan_catalog(query: str, notes: dict[str, str]) -> list:
    """The catalog source of `pipeline.scan`: catalog + need texts. Without the need file, or if
    it is broken, the catalog alone; the reason goes to `notes` (`NOTE_KEY`). Without the catalog,
    `NotApplicable`."""
    dictionary = remote_search.dictionary()
    groups, language = (
        ranking.term_groups(query, dictionary),
        ranking.parse_terms(query, dictionary)[1],
    )
    try:
        return search_needs(groups, language)
    except NotApplicable as error:
        candidates = only_catalog(query)  # without the catalog too: `NotApplicable`, no note
        notes[NOTE_KEY] = f"not applicable, catalog only: {error}"[:200]
        return candidates


def recipe_note(candidate: dict) -> list[str]:
    """Quality note: in which recipe sources (awesome, tldr, debian) the candidate was found."""
    return [f"need texts: {', '.join(candidate['recipes'])}"] if candidate.get("recipes") else []
