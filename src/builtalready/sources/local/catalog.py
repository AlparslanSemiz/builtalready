"""Local catalog source: a SQLite FTS5 file built from the OSSInsight (PingCAP) GitHub repository
dump (ODC-BY, frozen on 2026-10-22): repositories with 50+ stars that are not forks, with name,
description, topics and the Homebrew description. It needs no network and no quota, and it finds
a built-in tool with a weak description by its topic or Homebrew text. The file is outside the
repository (`paths.FILES["catalog"]`; `builtalready.builders.catalog_builder` builds it); without it
the source is "not applicable" and the need does not become unmeasurable. The file opens
read-only, queries take parameters, and terms are quoted FTS5 strings. Stars and push date are
stale: they only fill the empty cells of a candidate that got no live data."""

import contextlib
import itertools
import json
import math
import pathlib
import sqlite3
from collections.abc import Collection, Iterable, Iterator
from datetime import UTC, date, datetime
from typing import NamedTuple

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate, CatalogValues, by_name
from builtalready.core.need import language_filter, search_terms
from builtalready.core.selection import ranking
from builtalready.infra import errors, paths
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search

NEIGHBOR_MAX = 3  # most neighbor-topic searches
CATALOG_MAX = 10
PAIR_MIN = 10  # a term pair must occur together in this many repositories (rare pairs are noise)
ATTRIBUTION = "OSSInsight (PingCAP), ODC-BY"
FRESH_ATTRIBUTION = (
    "ClickHouse play github_repos_history (GitHub metadata; unclear license, demo service)"
)
# the language filter: one parameter twice, `sql_languages` (`{}`: the table alias)
LANGUAGE = "(? IS NULL OR lower({}.language) IN (SELECT value FROM json_each(?)))"
COLUMNS = "r.name, r.description, r.topics, r.brew, r.stars, r.license, r.language, r.pushed_at"
QUERY = (  # bm25 * log(stars); all fields weigh the same
    f"SELECT {COLUMNS}, r.archived FROM search JOIN repo r ON r.id = search.rowid "  # noqa: S608  # constants only
    f"WHERE search MATCH ? AND {LANGUAGE.format('r')} "
    "ORDER BY bm25(search) * log10(r.stars + 10) LIMIT ?"
)
# extra channels: plain bm25, 5 * `CATALOG_MAX` rows (pool for the small-tool score)
STARLESS = QUERY.replace(" * log10(r.stars + 10)", "").replace("LIMIT ?", "LIMIT 5 * ?")
FROZEN = "2026-10-22"  # day the dump froze (age is measured from it; `small_tool_score`)


def sql_languages(language: str | None) -> str | None:
    """The SQL parameter of the language filter: the languages it keeps as a JSON list for
    `json_each` (`language_filter.kept`); None without a filter."""
    return json.dumps(language_filter.kept(language)) if language else None


def catalog_path() -> pathlib.Path:
    """The main catalog file."""
    return paths.FILES["catalog"].path()


def fresh_path() -> pathlib.Path:
    """The fresh catalog (same schema)."""
    return paths.FILES["fresh-catalog"].path()


def names(path: pathlib.Path | None = None) -> set[str]:
    """Lower-case repository names in the catalog (the fresh one skips them); empty if no file."""
    try:
        return {name.lower() for (name,) in read_rows(path, "SELECT name FROM repo", ())}
    except NotApplicable:
        return set()


def metadata(path: pathlib.Path | None = None) -> dict[str, str]:
    """The `meta` table of the file (build date, source); empty if it is missing or broken."""
    try:
        return {
            str(key): str(value)
            for key, value in read_rows(path, "SELECT key, value FROM meta", ())
        }
    except NotApplicable:
        return {}


def snapshot_day(path: pathlib.Path) -> date | None:
    """The day of the data in a fresh catalog (its latest source snapshot); None if unknown."""
    try:
        return date.fromisoformat(metadata(path).get("last_snapshot", "")[:10])
    except ValueError:
        return None


def fts_expression(groups: Iterable[set[str]]) -> str:
    """FTS5 query from term groups: OR inside and between groups. Each term is a double-quoted
    string (quotes inside are doubled), so a user term cannot become an FTS5 operator."""
    terms = sorted({term for group in groups for term in group if term.strip()})
    return " OR ".join(quoted(term) for term in terms)


def _license(key: str | None) -> str:
    """GitHub license key (mit, other) in table form (MIT, NOASSERTION); "none" if empty."""
    if not key:
        return "none"
    return "NOASSERTION" if key == "other" else key.upper()


def catalog_candidate(row: tuple, rank: int) -> Candidate | None:
    """Candidate from a catalog row. Live measures stay "?" (GitHub or enrichment fills them);
    the stale catalog values wait in the `catalog` field (`fill_from_catalog`)."""
    name, description, topics, brew, stars, license_, language, pushed, archived = row
    if not isinstance(name, str) or not candidate_rows.REPO_NAME.fullmatch(name):
        return None  # untrusted dump row: no repository name, no candidate
    stale: CatalogValues = {
        "stars": stars,
        "last_push": (pushed or "?")[:10],
        "license": _license(license_),
        "archived": bool(archived),
    }
    topic_list: list[str] = [*(topics or "").split()]
    return {
        **candidate_rows.empty_candidate(name, f"https://github.com/{name}"),
        "text": " ".join(
            part[: candidate_rows.DESCRIPTION_MAX]
            for part in (name, description, topics, brew)
            if part
        ),
        "topics": topic_list,
        "language": language or "",
        "description": description or "?",
        "rrf": ranking.rrf(rank),
        "catalog": stale,
    }


@contextlib.contextmanager
def _connect(path: pathlib.Path | None) -> Iterator[sqlite3.Connection]:
    """Open the catalog read-only. A missing, broken or old-schema file raises `NotApplicable`
    (the table shows the reason and "rebuild it"; the need does not become unmeasurable)."""
    path = path or catalog_path()
    if not path.is_file():
        raise NotApplicable(
            f"no catalog on this machine ({path}; build it: builtalready build-catalog)"
        )
    try:
        address = f"{path.resolve().as_uri()}?mode=ro"
        with contextlib.closing(sqlite3.connect(address, uri=True)) as connection:
            yield connection
    except sqlite3.Error as error:
        raise NotApplicable(
            f"broken catalog: rebuild it (builtalready build-catalog; {error})"[:160]
        ) from error


def read_rows(path: pathlib.Path | None, query: str, params: tuple) -> list:
    """Run a query with parameters on the read-only catalog (`_connect`)."""
    with _connect(path) as connection:
        return connection.execute(query, params).fetchall()


def quoted(term: str) -> str:
    """Make the term an FTS5 string (quotes inside are doubled): a user term is no operator."""
    return '"{}"'.format(term.replace('"', '""'))


def sentence_pairs(terms: list[str], path: pathlib.Path | None = None) -> list[tuple[str, str]]:
    """Term pairs of a long sentence, ranked by how strongly they occur together in the catalog
    (PMI: documents with the pair * N / product of the two term counts). Concept pairs like "tls
    certificates", "amazon s3" or "disk space" come before filler pairs like "sits front". No
    model. Empty if there is no catalog or no pair (the caller keeps the sentence order)."""
    try:
        with _connect(path) as connection:
            # one index entry per row; counting the rows does not read the indexed text
            total = connection.execute("SELECT count(*) FROM repo").fetchone()[0]
            single = {term: _count_with(connection, term) for term in terms}
            pairs = [
                (left, right, _count_with(connection, left, right))
                for left, right in itertools.combinations(terms, 2)
            ]
    except NotApplicable:
        return []
    strength = [
        (math.log(both * total / (single[left] * single[right])), left, right)
        for left, right, both in pairs
        if both >= PAIR_MIN
    ]
    return [(left, right) for _, left, right in sorted(strength, key=lambda item: -item[0])]


def _count_with(connection: sqlite3.Connection, *terms: str) -> int:
    """How many repositories have all the terms."""
    expression = " AND ".join(quoted(term) for term in terms)
    return connection.execute(
        "SELECT count(*) FROM search WHERE search MATCH ?", (expression,)
    ).fetchone()[0]


def search_catalog(
    groups: list[set[str]],
    language: str | None,
    path: pathlib.Path | None = None,
    query: str = QUERY,
) -> list[Candidate]:
    """The first `CATALOG_MAX` candidates by bm25 * log(stars) with the language filter (`query`:
    `STARLESS` for plain bm25). A missing or broken file raises `NotApplicable` (`read_rows`)."""
    expression = fts_expression(groups)
    languages = sql_languages(language)
    rows = read_rows(path, query, (expression or '""', languages, languages, CATALOG_MAX))
    if not expression:
        return []
    candidates = (catalog_candidate(row, rank) for rank, row in enumerate(rows, 1))
    return [candidate for candidate in candidates if candidate]


TOPIC_QUERY = (  # neighbor topic: phrase in `topics`, by stars; Python checks the exact topic
    f"SELECT {COLUMNS}, r.archived FROM search JOIN repo r ON r.id = search.rowid "  # noqa: S608  # constants only
    f"WHERE search MATCH ? AND {LANGUAGE.format('r')} ORDER BY r.stars DESC LIMIT ?"
)


def search_topic(
    topic: str, language: str | None, path: pathlib.Path | None = None
) -> list[Candidate]:
    """Neighbor-topic search in the catalog instead of the GitHub quota: repositories with exactly
    this topic, by stars, the first `CATALOG_MAX` (the topic is a quoted FTS5 phrase). A missing
    file raises `NotApplicable`."""
    expression = 'topics : "{}"'.format(" ".join(topic.replace('"', " ").replace("-", " ").split()))
    languages = sql_languages(language)
    rows = read_rows(path, TOPIC_QUERY, (expression, languages, languages, 5 * CATALOG_MAX))
    exact = [row for row in rows if topic in (row[2] or "").split()][:CATALOG_MAX]
    candidates = (catalog_candidate(row, rank) for rank, row in enumerate(exact, 1))
    return [candidate for candidate in candidates if candidate]


def scan_topic(query: str, topic: str) -> list[Candidate]:
    """Neighbor topic: in the catalog first (no quota), else by GitHub search."""
    try:
        return search_topic(topic, search_terms.parse_terms(query, remote_search.dictionary())[1])
    except NotApplicable:
        return remote_search.search_neighbors(query, topic)


def strong_pairs(query: str) -> list[tuple[str, str]]:
    """Strong pairs for the GitHub variants of a long sentence (over `search_terms.LONG` terms)."""
    terms, _ = search_terms.parse_terms(query, remote_search.dictionary())
    return sentence_pairs(terms) if len(terms) > search_terms.LONG else []


def scan_catalog(query: str) -> list[Candidate]:
    """Catalog search with the term groups and language filter of the query (`pipeline.scan`)."""
    dictionary = remote_search.dictionary()
    return search_catalog(
        search_terms.term_groups(query, dictionary), search_terms.parse_terms(query, dictionary)[1]
    )


def fill_from_catalog(candidates: dict[str, Candidate], absent: Collection[str]) -> None:
    """Fill the empty ("?") stars, push date and license of a catalog candidate that got no live
    data with the stale catalog values (note: `catalog_note`). Live values always come first. If
    the live read did not find the repository (`absent`: confirmed by HTTP 404; deleted or
    renamed), the candidate is dropped."""
    for key, candidate in list(candidates.items()):
        stale = candidate.pop("catalog", None)
        if not stale or candidate["stars"] != "?":
            continue
        if candidate["name"].lower() in absent:
            del candidates[key]
            continue
        row = by_name(candidate)
        for field, value in (
            ("stars", stale["stars"]),
            ("last_push", stale["last_push"]),
            ("license", stale["license"]),
        ):
            if row.get(field, "?") == "?":
                row[field] = value
        candidate["archived"] = candidate.get("archived") or stale["archived"]
        candidate["catalog_stale"] = True


def catalog_note(candidate: Candidate) -> list[str]:
    """Quality note: says so when the measures come from the (stale) catalog, not live."""
    return ["metrics from the catalog (stale)"] if candidate.get("catalog_stale") else []


class ScanNotes(NamedTuple):
    """What the scan of one query has noted so far; `scan_neighbors` adds to the first two."""

    examined: list[str]  # sources that answered
    unavailable: dict[str, str]  # what failed -> why
    absent: list[str]  # repositories that GitHub does not have


def scan_neighbors(
    query: str,
    candidates: dict[str, Candidate],
    groups: list[set[str]],
    notes: ScanNotes,
) -> list[str]:
    """Look around: up to `NEIGHBOR_MAX` extra searches on the common topics of the first
    candidates (in the local catalog first, else on GitHub: `scan_topic`). Found candidates are
    marked "neighbor (topic:…)". Returns the topics searched. Adds the new rows to
    `candidates` and the source, or its error, to `notes`."""
    first = ranking.rank_all(candidates.values(), groups, datetime.now(UTC).date())[:10]
    topics = ranking.neighbor_topics(
        first, groups, set(remote_search.dictionary()["generic_topics"]), NEIGHBOR_MAX
    )
    try:
        for topic in topics:
            candidate_rows.add_candidates(
                candidates, scan_topic(query, topic), f"neighbor (topic:{topic})"
            )
    except errors.ERRORS as error:
        notes.unavailable["neighbor"] = errors.reason_of(error)[:200]
        return topics
    fill_from_catalog(candidates, notes.absent)  # stale measures of neighbors from the catalog
    if topics:
        notes.examined.append("neighbor")
    return topics
