"""Hub index: what people list in collections of tools, in a local SQLite FTS5 file.

The hubs are awesome lists, the CNCF landscape, GitHub Explore, fmhy and Stack Exchange
softwarerecs (`hubs.toml`). A row has hub, section path and address, name, address, description,
`repo` if the address is a GitHub repository and `stars` if it is in the catalog. A row whose
address is its section address (a topic page, a question) is no tool but a mine address.

The `tool` table counts the independent hubs per tool ("in N lists": a quality signal that does not
go to the judge).

The index is on by default and off with `BUILTALREADY_HUBS=0` or without the file (`is_enabled`). It
is read here (queries in `hub_queries`) and built by `builtalready.builders.hub_builder`; search
terms are quoted FTS5 strings."""

import contextlib
import json
import os
import pathlib
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import empty_candidate, is_repo
from builtalready.core.need import search_terms
from builtalready.core.texts import hub_text
from builtalready.core.texts.recipe_text import github_name
from builtalready.core.wording import counted
from builtalready.infra import paths
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search
from builtalready.sources.local import hub_queries
from builtalready.sources.local.catalog import fts_expression

DEEP = 50  # candidates of a query
MAP_FIRST = 5  # section addresses of a query
NEIGHBOR_FIRST = 10  # neighbors of a tool
# extra evidence for the judge
LIST_PHRASES = 2  # list descriptions per tool
LIST_CHARS = 300  # characters of each
# A term in more than this share of the rows does not discriminate (bm25 weight < 1.7; badges in
# section paths put https, github, awesome into most rows) but makes the match 3-5 times bigger
FREQUENT_RATIO = 0.15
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


class Hub(NamedTuple):
    """A hub in the index: name (e.g. an awesome list), address, its parent record, license."""

    name: str
    address: str
    record: str
    license_: str


class _ToolRow(NamedTuple):
    """One row of `hub_queries.TOOLS`, in its column order."""

    repo: str | None
    name: str
    address: str
    description: str | None
    stars: int | None
    hub: str
    section: str
    license_: str | None
    score: float
    hub_count: int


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
    """Run a search query (`sql` takes the FTS5 expression and the limit); empty without terms."""
    groups = search_terms.term_groups(query, remote_search.dictionary())
    terms = sorted({term for group in groups for term in group if term.strip()})
    if not terms:
        return []
    with _connect(path) as connection:
        return connection.execute(sql, (_rare_terms(connection, terms), limit)).fetchall()


def _rare_terms(connection: sqlite3.Connection, terms: list[str]) -> str:
    """FTS5 expression (OR) of the terms without those in more than `FREQUENT_RATIO` of the rows;
    if all are frequent, the rarest one stays."""
    row_count = int(connection.execute(hub_queries.ROW_COUNT).fetchone()[0])
    threshold = row_count * FREQUENT_RATIO
    count = {
        term: connection.execute(hub_queries.COUNT, (fts_expression([{term}]),)).fetchone()[0]
        for term in terms
    }
    rare = {term for term in terms if count[term] <= threshold}
    if not rare:
        rare = {min(terms, key=lambda term: count[term])}
    return fts_expression([rare])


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
    rows = _query(hub_queries.SCORE + hub_queries.TOOLS, query, deep, path)
    return [_candidate(_ToolRow(*row)) for row in rows]


def _candidate(row: _ToolRow) -> Candidate:
    """The candidate row of one matching tool."""
    if row.repo:
        candidate = empty_candidate(row.repo, f"https://github.com/{row.repo}")
    else:
        candidate = empty_candidate(hub_text.visible_name(row.address), row.address)
    attribution = [row.license_] if str(row.license_).startswith("CC-BY") else []
    marks = [counted(row.hub_count, "list"), *attribution]
    return {
        **candidate,
        "text": f"{row.name} {row.description} {row.section}",
        "description": row.description or "?",
        "sources": [_label(row.hub, row.section, row.stars, marks)],
        "in_catalog": row.stars is not None,
        "listed_in": row.hub_count,
    }


def hub_map(query: str, first: int = MAP_FIRST, path: pathlib.Path | None = None) -> list[str]:
    """Addresses of the hub sections most relevant to the need (at most `first`; for the web
    producer: "look at these pages first"). Only https section addresses that start with the
    registered address of the hub (the index returns the address it built itself). A missing or
    broken file raises `NotApplicable`."""
    rows = _query(hub_queries.SCORE + hub_queries.MAP, query, first, path)
    return [address for address, _ in rows]


def neighbors(
    tool: str, first: int = NEIGHBOR_FIRST, path: pathlib.Path | None = None
) -> list[str]:
    """GitHub repos (`owner/name`) among the first `first` neighbors of a tool (`owner/name` or an
    address) in the narrow sections of the same hub (`NARROW` tools), by the number of independent
    sections they share (a copy cluster counts once). A missing or broken file raises
    `NotApplicable`."""
    key = _key(tool)
    with _connect(path) as connection:
        rows = connection.execute(hub_queries.NEIGHBORS, (key, *NARROW, key, first)).fetchall()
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
    by_key = {}
    for candidate in candidates:
        name = candidate["name"]
        by_key[_key(name if is_repo(name) else candidate["url"])] = candidate
    with _connect(path) as connection:
        keys = json.dumps(list(by_key))
        for key, count in connection.execute(hub_queries.LISTED_IN, (keys,)):
            by_key[key]["listed_in"] = count
        for new, old_names in (alias or {}).items():
            if new in by_key:
                names = json.dumps([new, *old_names])
                row = connection.execute(hub_queries.COMBINED, (names,)).fetchone()
                by_key[new]["listed_in"] = row[0]


def descriptions(names: list[str], path: pathlib.Path | None = None) -> dict[str, str]:
    """Tool name (lower case) to its longest `LIST_PHRASES` descriptions in independent lists (extra
    evidence for the judge, `extra_evidence`); a tool that is in no list is absent."""
    result: dict[str, list[str]] = {}
    wanted = json.dumps([name.lower() for name in names])
    with _connect(path) as connection:
        for key, text in connection.execute(hub_queries.DESCRIPTIONS, (wanted,)):
            phrases = result.setdefault(key, [])
            plain = " ".join(str(text or "").split())[:LIST_CHARS]
            is_repeated = any(plain in known for known in phrases)
            if plain and len(phrases) < LIST_PHRASES and not is_repeated:
                phrases.append(plain)
    return {name: "\n".join(known) for name, known in result.items() if known}


def count_awesome_lists(candidates: list[Candidate]) -> None:
    """Write into every candidate in how many independent awesome lists it appears (`awesome`; a
    rank score), from the local hub index: `ecosystems.add_package_facts` does not ask the remote
    site for a filled field (measured: one request took 34 s). Without an index nothing changes
    and the site stays the fallback."""
    if not is_enabled():
        return
    with contextlib.suppress(NotApplicable):
        list_counts(candidates)
        for candidate in candidates:
            candidate["awesome"] = candidate.get("listed_in", 0)
