"""Need texts: search the catalog by what other people wrote about the tools.

The texts are entries and sections of the hub index, definitions and examples of tldr-pages, and
long Debian package descriptions, in a local SQLite FTS5 file (`paths.FILES["needs"]`, built by
`builtalready.builders.needs_builder`). No model, no network at query time; read-only, and terms are
quoted FTS5 strings.

Each source has its own list (bm25 * log10(stars + 10), first `DEEP`). These and the catalog list
merge by RRF (k = 10), and the first `CATALOG_MAX` candidates return. Measured: one table for all
texts leans on the long documents, separate lists work well.

If the file is missing or broken, the catalog runs alone and a note says so."""

import contextlib
import pathlib
import sqlite3
from collections.abc import Iterator

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Side
from builtalready.core.need import search_terms
from builtalready.core.selection import ranking
from builtalready.infra import paths
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search
from builtalready.sources.local.catalog import (
    CATALOG_MAX,
    LANGUAGE,
    QUERY,
    catalog_candidate,
    catalog_path,
    fts_expression,
    sql_languages,
)
from builtalready.sources.local.catalog import scan_catalog as only_catalog

ATTRIBUTION = (
    "awesome lists and the hub index (license per list, hubs.toml; awesome.ecosyste.ms and Stack "
    "Exchange CC BY-SA 4.0), tldr-pages (CC BY 4.0), Debian package descriptions (package licenses)"
)
SOURCES = ("awesome", "tldr", "debian")
DEEP = 50  # list depth per source (also for the catalog list); the measured value
NOTE_KEY = Side("need-texts", "file")  # the catalog alone still answers
RECIPE = (  # per source: bm25 * log stars (the star weight is needed: measured), language filter
    "SELECT m.catalog_id, m.name FROM recipe JOIN text m ON m.id = recipe.rowid "  # noqa: S608  # constants only
    f"WHERE recipe MATCH ? AND m.source = ? AND {LANGUAGE.format('m')} "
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
        ) as connection:
            connection.execute("ATTACH DATABASE ? AS k", (f"{catalog.resolve().as_uri()}?mode=ro",))
            yield connection
    except sqlite3.Error as error:  # a SQLite message can carry text of the file: class name only
        reason = type(error).__name__
        raise NotApplicable(
            f"broken need texts: rebuild them (builtalready build-needs; {reason})"
        ) from error


def _lists(
    connection: sqlite3.Connection, expression: str, language: str | None
) -> tuple[dict, list[list[str]]]:
    """The catalog list and the recipe list of each source (lower-case names), and a map from name
    to catalog row or catalog id."""
    rows: dict[str, tuple | int] = {}
    languages = sql_languages(language)
    catalog_rows = [
        row
        for row in connection.execute(QUERY, (expression, languages, languages, DEEP))
        if isinstance(row[0], str)
    ]
    lists = [[row[0].lower() for row in catalog_rows]]
    rows.update((row[0].lower(), row) for row in catalog_rows)
    for source in SOURCES:  # a row of the wrong type (a broken or edited file) is dropped
        found = [
            (catalog_id, name)
            for catalog_id, name in connection.execute(
                RECIPE, (expression, source, languages, languages, DEEP)
            )
            if isinstance(catalog_id, int) and isinstance(name, str)
        ]
        lists.append([name.lower() for _, name in found])
        for row_id, name in found:
            rows.setdefault(name.lower(), row_id)
    return rows, lists


def _candidate(
    connection: sqlite3.Connection, row: tuple | int, rank: int, recipe: list[str]
) -> Candidate | None:
    """Candidate of the fused order, from the catalog row (`catalog_candidate`); if it came from a
    recipe list, its row is read by id. The recipe text counts for relevance and `recipes` says in
    which recipe sources it was found."""
    record = connection.execute(CATALOG_ROW, (row,)).fetchone() if isinstance(row, int) else row
    candidate = catalog_candidate(record, rank) if record else None
    if candidate and recipe:
        texts = connection.execute(TEXTS, (candidate["name"],)).fetchall()
        extra = " ".join(
            text[: candidate_rows.DESCRIPTION_MAX]
            for source, text in texts
            if source in recipe and isinstance(text, str)
        )
        text = f"{candidate.get('text', '')} {extra}".strip()
        candidate.update({"text": text, "recipes": recipe})
    return candidate


def search_needs(
    groups: list[set[str]],
    language: str | None,
    path: pathlib.Path | None = None,
    catalog: pathlib.Path | None = None,
) -> list[Candidate]:
    """RRF of the catalog and recipe lists: the first `CATALOG_MAX` candidates. A missing or broken
    file raises `NotApplicable`."""
    expression = fts_expression(groups)
    with _connect(path or needs_path(), catalog or catalog_path()) as connection:
        if not expression:
            return []
        rows, lists = _lists(connection, expression, language)
        candidates = []
        for rank, name in enumerate(ranking.rrf_order(lists), 1):
            recipe = [
                source
                for source, source_names in zip(SOURCES, lists[1:], strict=True)
                if name in source_names
            ]
            if candidate := _candidate(connection, rows[name], rank, recipe):
                candidates.append(candidate)
            if len(candidates) == CATALOG_MAX:
                break
    return candidates


def scan_catalog(query: str, notes: Failures) -> list[Candidate]:
    """The catalog source of `pipeline.scan`: catalog + need texts. Without the need file, or if
    it is broken, the catalog alone; the reason goes to `notes` (`NOTE_KEY`). Without the catalog,
    `NotApplicable`."""
    dictionary = remote_search.dictionary()
    groups = search_terms.term_groups(query, dictionary)
    language = search_terms.parse_terms(query, dictionary)[1]
    try:
        return search_needs(groups, language)
    except NotApplicable as error:
        candidates = only_catalog(query)  # without the catalog too: `NotApplicable`, no note
        notes[NOTE_KEY] = f"not applicable, catalog only: {error}"[:200]
        return candidates


def recipe_note(candidate: Candidate) -> list[str]:
    """Quality note: in which recipe sources (awesome, tldr, debian) the candidate was found."""
    return [f"need texts: {', '.join(recipes)}"] if (recipes := candidate.get("recipes")) else []
