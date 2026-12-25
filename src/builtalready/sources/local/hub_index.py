"""Hub index: the rows of collections where people list tools (awesome lists, CNCF landscape,
GitHub Explore, fmhy, Stack Exchange softwarerecs; registry `hubs.toml`) in a local SQLite FTS5
file. A row has hub, section path and address, name, address, description, `repo` if the address
is a GitHub repo and `stars` if it is in the catalog. The `tool` table counts the independent hubs
per tool ("in N lists": a quality signal that does not go to the judge). A row whose address is
its section address (a topic page, a question) is no tool but a mine address. The index is on by
default and off with `BUILTALREADY_HUBS=0` or without the file (`is_enabled`); the file is read-only
(`builtalready.builders.hub_builder` builds it) and terms are quoted FTS5 strings."""

import contextlib
import json
import os
import pathlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import NamedTuple

from builtalready.core.parsing import Candidate, counted, empty_candidate, is_repo
from builtalready.core.selection import ranking
from builtalready.core.texts import hub_text
from builtalready.core.texts.recipe_text import github_name
from builtalready.infra import paths
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search
from builtalready.sources.local.catalog import fts_expression

DEEP, MAP_FIRST, NEIGHBOR_FIRST = 50, 5, 10
LIST_PHRASES, LIST_CHARS = 2, 300  # list descriptions per tool (extra evidence for the judge)
# A term in more than this share of the rows does not discriminate (bm25 weight < 1.7; badges in
# section paths put https, github, awesome into most rows) but makes the match 3-5 times bigger
FREQUENT_RATIO = 0.15
COUNT = "SELECT count(*) FROM search WHERE search MATCH ?"
ROW_COUNT = (  # written at indexing (counting a cold file takes ~0.15 s); max rowid is no count
    "SELECT coalesce((SELECT value FROM progress WHERE key = 'row_count'), "
    "(SELECT count(*) FROM entry))"
)
NARROW = (2, 40)  # range of tools in a section that counts as a neighborhood
SCHEMA = """
CREATE TABLE IF NOT EXISTS hub(name TEXT PRIMARY KEY, url TEXT, record TEXT, license TEXT,
  date TEXT);
CREATE TABLE IF NOT EXISTS section(id INTEGER PRIMARY KEY, part TEXT, hub TEXT, path TEXT,
  url TEXT, UNIQUE(part, path, url));
CREATE TABLE IF NOT EXISTS entry(id INTEGER PRIMARY KEY, section INT, name TEXT, url TEXT,
  description TEXT, key TEXT, repo TEXT, stars INT);
CREATE INDEX IF NOT EXISTS entry_section ON entry(section);
CREATE INDEX IF NOT EXISTS entry_key ON entry(key);
CREATE VIEW IF NOT EXISTS entry_view AS SELECT s.*, b.id AS section_id, b.hub,
  b.path AS section_path, b.url AS section_url FROM entry s JOIN section b ON b.id = s.section;
CREATE TABLE IF NOT EXISTS done(part TEXT PRIMARY KEY, entry INT, date TEXT);
CREATE TABLE IF NOT EXISTS progress(key TEXT PRIMARY KEY, value TEXT);
"""  # the section is its own table: path and address are not repeated per row (file 35% smaller)
# The FTS5 helper function (bm25) cannot be used in an aggregate: first the row scores (`e`; only
# row number and score: wide columns are read only for the chosen tools), then the aggregate. The
# section name weighs half: it is the same in every row of the section, not the tool's own word
SCORE = (
    "WITH e AS MATERIALIZED (SELECT rowid AS id, bm25(search, 1.0, 1.0, 0.5) AS p FROM search "
    "WHERE search MATCH ?) "
)
# The BEST row per tool (not the sum: a famous tool in many lists and a noisy list came first for
# every query; on the development set the short top 10 went from 10 to 16 of 20) * log stars * log
# independent hubs (`tool_rank.multiplier`, computed per row at indexing). With SQLite `min` the
# other columns also come from the chosen row. The order comes from the narrow table; name and
# description are read only for the first `?` tools (reading the wide row made it 3-10 times slower)
TOOLS = (
    ", y AS (SELECT r.tool, e.id, min(e.p) AS p, r.multiplier FROM e "
    "JOIN tool_rank r ON r.id = e.id GROUP BY r.tool ORDER BY min(e.p) * r.multiplier LIMIT ?) "
    "SELECT s.repo, s.name, s.url, s.description, s.stars, b.hub, b.path, h.license, y.p, "
    "a.hub_count FROM y JOIN entry s ON s.id = y.id JOIN section b ON b.id = s.section "
    "JOIN hub h ON h.name = b.hub JOIN tool a ON a.id = y.tool ORDER BY y.p * y.multiplier"
)
MAP = (  # per section: sum of the matching row scores / sqrt(section size) (a huge section does
    # not win); a section of a copy cluster counts once; only https and an address that starts
    # with the registered address of the hub; `min`: the group's address is the best row's
    "SELECT b.url, min(e.p) FROM e "
    "JOIN entry s ON s.id = e.id JOIN section b ON b.id = s.section JOIN hub h ON h.name = b.hub "
    "LEFT JOIN hub_cluster k ON k.hub = b.hub WHERE b.url LIKE 'https://%' "
    "AND substr(b.url, 1, length(h.url)) = h.url GROUP BY coalesce(k.cluster, b.hub), b.path "
    "ORDER BY sum(e.p) / sqrt((SELECT count(*) FROM entry t WHERE t.section = b.id)) LIMIT ?"
)
NEIGHBORS = (  # the other tools in the narrow sections of a tool, by independent sections shared
    "WITH b AS (SELECT DISTINCT section FROM entry_view WHERE key = ? AND url != section_url), "
    "u AS (SELECT s.* FROM entry_view s WHERE s.section IN b AND s.url != s.section_url), "
    "d AS (SELECT section FROM u GROUP BY section HAVING count(DISTINCT key) BETWEEN ? AND ?) "
    "SELECT min(u.repo), "
    "count(DISTINCT coalesce(k.cluster, u.hub) || char(31) || u.section_path) AS c FROM u "
    "LEFT JOIN hub_cluster k ON k.hub = u.hub WHERE u.section IN d AND u.key != ? "
    "GROUP BY u.key ORDER BY c DESC, u.key LIMIT ?"
)
LISTED_IN = "SELECT key, hub_count FROM tool WHERE key IN (SELECT value FROM json_each(?))"
COMBINED = (  # independent hub count of several names (a renamed repo), by the `tool` rule
    "SELECT count(DISTINCT CASE WHEN s.hub NOT IN (SELECT hub FROM junk_hub) "
    "THEN coalesce(k.cluster, s.hub) END) FROM entry_view s "
    "LEFT JOIN hub_cluster k ON k.hub = s.hub "
    "WHERE s.key IN (SELECT value FROM json_each(?)) AND s.url != s.section_url"
)
DESCRIPTIONS = (  # list descriptions of a tool (junk lists excluded), longest first
    "SELECT DISTINCT s.key, s.description FROM entry_view s WHERE s.key IN (SELECT value FROM "
    "json_each(?)) AND s.url != s.section_url AND s.hub NOT IN (SELECT hub FROM junk_hub) "
    "ORDER BY length(s.description) DESC"
)


class Hub(NamedTuple):
    """A hub in the index: name (e.g. an awesome list), address, its parent record, license."""

    name: str
    address: str
    record: str
    license_: str


def index_path() -> pathlib.Path:
    """The hub index file."""
    return paths.FILES["hubs"].path()


def write(connection: sqlite3.Connection, part: str, hub: Hub, rows: list[hub_text.Row]) -> None:
    """Write the rows of a part (its old rows are deleted first: renewal in place) and mark the
    part done. The caller commits."""
    day = datetime.now(UTC).date().isoformat()
    connection.execute("INSERT OR REPLACE INTO hub VALUES (?, ?, ?, ?, ?)", (*hub, day))
    delete_part(connection, part)
    section_ids: dict[tuple[str, str], int] = {}
    for row in rows:
        if (row.section, row.section_address) not in section_ids:
            section_ids[row.section, row.section_address] = (
                connection.execute(
                    "INSERT INTO section(part, hub, path, url) VALUES (?, ?, ?, ?)",
                    (part, hub.name, row.section, row.section_address),
                ).lastrowid
                or 0
            )
    connection.executemany(
        "INSERT INTO entry(section, name, url, description, key, repo) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                section_ids[row.section, row.section_address],
                row.name,
                row.address,
                row.description,
                hub_text.key(row.address),
                github_name(row.address),
            )
            for row in rows
        ],
    )
    connection.execute("INSERT OR REPLACE INTO done VALUES (?, ?, ?)", (part, len(rows), day))


def has_rows(connection: sqlite3.Connection, part: str) -> bool:
    """Whether the index holds rows of the part (a section exists only with its rows)."""
    found = connection.execute("SELECT 1 FROM section WHERE part = ? LIMIT 1", (part,))
    return found.fetchone() is not None


def delete_part(connection: sqlite3.Connection, part: str) -> None:
    """Delete the rows, sections and done mark of a part. The caller commits."""
    connection.execute(
        "DELETE FROM entry WHERE section IN (SELECT id FROM section WHERE part = ?)", (part,)
    )
    connection.execute("DELETE FROM section WHERE part = ?", (part,))
    connection.execute("DELETE FROM done WHERE part = ?", (part,))


@contextlib.contextmanager
def _connect(path: pathlib.Path | None) -> Iterator[sqlite3.Connection]:
    path = path or index_path()
    if not path.is_file():
        raise NotApplicable(f"no hub index ({path}; build it: builtalready build-hubs)")
    try:
        with contextlib.closing(
            sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        ) as connection:
            yield connection
    except sqlite3.Error as error:  # a SQLite message can carry text of the file: class name only
        reason = type(error).__name__
        raise NotApplicable(f"the hub index is broken or being built ({reason})") from error


def _query(sql: str, query: str, limit: int, path: pathlib.Path | None) -> list[tuple]:
    terms = sorted(
        {
            term
            for group in ranking.term_groups(query, remote_search.dictionary())
            for term in group
            if term.strip()
        }
    )
    if not terms:
        return []
    with _connect(path) as connection:
        return connection.execute(sql, (_rare_terms(connection, terms), limit)).fetchall()


def _rare_terms(connection: sqlite3.Connection, terms: list[str]) -> str:
    """FTS5 expression (OR) of the terms without those in more than `FREQUENT_RATIO` of the rows;
    if all are frequent, the rarest one stays."""
    threshold = int(connection.execute(ROW_COUNT).fetchone()[0]) * FREQUENT_RATIO
    count = {
        term: connection.execute(COUNT, (fts_expression([{term}]),)).fetchone()[0] for term in terms
    }
    return fts_expression(
        [
            {term for term in terms if count[term] <= threshold}
            or {min(terms, key=lambda term: count[term])}
        ]
    )


def _label(hub: str, section: str, stars: object, extra: list[str]) -> str:
    """Candidate source: hub > section, then (list count, a mark if not in the catalog, the
    attribution for a CC BY license)."""
    extra = [*extra, *(["not in the catalog"] if stars is None else [])]
    return f"hub index: {hub} > {section or '-'}"[:90] + f" ({', '.join(extra)})"


def candidate_list(
    query: str, deep: int = DEEP, path: pathlib.Path | None = None
) -> list[Candidate]:
    """Tools that match the query (at most `deep`), as sorted candidate rows. A GitHub repo is named
    `owner/name`, any other tool by host and path of its address (the name in the list is free
    text: it stays in the search text only). A missing or broken file raises `NotApplicable`."""
    candidates = []
    for repo, name, address, description, stars, hub, section, license_, _, count in _query(
        SCORE + TOOLS, query, deep, path
    ):
        candidate = (
            empty_candidate(repo, f"https://github.com/{repo}")
            if repo
            else empty_candidate(hub_text.visible_name(address), address)
        )
        attribution = [license_] if str(license_).startswith("CC-BY") else []
        candidates.append(candidate | {
            "text": f"{name} {description} {section}", "description": description or "?",
            "sources": [_label(hub, section, stars, [counted(count, "list"), *attribution])],
            "in_catalog": stars is not None, "listed_in": count,
        })  # fmt: skip
    return candidates


def hub_map(query: str, first: int = MAP_FIRST, path: pathlib.Path | None = None) -> list[str]:
    """Addresses of the hub sections most relevant to the need (at most `first`; for the web
    producer: "look at these pages first"). Only https section addresses that start with the
    registered address of the hub (the index returns the address it built itself). A missing or
    broken file raises `NotApplicable`."""
    return [address for address, _ in _query(SCORE + MAP, query, first, path)]


def neighbors(
    tool: str, first: int = NEIGHBOR_FIRST, path: pathlib.Path | None = None
) -> list[str]:
    """GitHub repos (`owner/name`) among the first `first` neighbors of a tool (`owner/name` or an
    address) in the narrow sections of the same hub (`NARROW` tools), by the number of independent
    sections they share (a copy cluster counts once). A missing or broken file raises
    `NotApplicable`."""
    key = _key(tool)
    with _connect(path) as connection:
        rows = connection.execute(NEIGHBORS, (key, *NARROW, key, first)).fetchall()
    return [repo for repo, _ in rows if repo]


def _key(tool: str) -> str:
    """The tool id in the index: `hub_text.key` for an address, lower case for `owner/name`."""
    return hub_text.key(tool) if "://" in tool else tool.strip().lower()


def is_enabled() -> bool:
    """Does the index take part in the product? On by default, `BUILTALREADY_HUBS=0` turns it off;
    off without the file (no error, the behaviour is the same as without an index)."""
    return os.environ.get("BUILTALREADY_HUBS") != "0" and index_path().is_file()


def list_counts(
    candidates: list[Candidate],
    path: pathlib.Path | None = None,
    alias: dict[str, set[str]] | None = None,
) -> None:
    """Write into every candidate in how many independent lists it appears (`listed_in`; the
    judge does not see it, the last order of a quick search counts it as a sign of use:
    `use_order`). For a known rename (`alias`: new name to old
    names, from the verification) the lists of both names merge; an unknown rename is counted by
    the name as it is. A missing or broken file raises `NotApplicable`."""
    keys = {
        _key(candidate["name"] if is_repo(candidate["name"]) else candidate["url"]): candidate
        for candidate in candidates
    }
    with _connect(path) as connection:
        for key, count in connection.execute(LISTED_IN, (json.dumps(list(keys)),)):
            keys[key]["listed_in"] = count
        for new, old_names in (alias or {}).items():
            if new in keys:
                names = json.dumps([new, *old_names])
                keys[new]["listed_in"] = connection.execute(COMBINED, (names,)).fetchone()[0]


def descriptions(names: list[str], path: pathlib.Path | None = None) -> dict[str, str]:
    """Tool name (lower case) to its longest `LIST_PHRASES` descriptions in independent lists (extra
    evidence for the judge, `extra_evidence`); a tool that is in no list is absent."""
    result: dict[str, list[str]] = {}
    with _connect(path) as connection:
        for key, text in connection.execute(
            DESCRIPTIONS, (json.dumps([name.lower() for name in names]),)
        ):
            phrases = result.setdefault(key, [])
            plain = " ".join(str(text or "").split())[:LIST_CHARS]
            if (
                plain
                and len(phrases) < LIST_PHRASES
                and not any(plain in known for known in phrases)
            ):
                phrases.append(plain)
    return {name: "\n".join(known) for name, known in result.items() if known}
