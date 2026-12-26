"""Indexing of the hub index (`hub_builder` calls it at the end of a run).

It adds the stars of the catalog to the repositories, finds copy or translation lists (overlap
rule), finds personal star dumps (`hub_text.is_star_dump`), counts the independent hubs per tool
(`tool`), builds the narrow table for the candidate order (`tool_rank`) and FTS5. All of it is
computed again at each build, so a changed rule applies in place."""

import pathlib
import sqlite3
from collections import Counter, defaultdict

from builtalready.core.texts import hub_text

# `tool_rank` is a narrow copy of the tool row (row id, tool id, log stars x log independent hubs):
# the candidate order is found without reading the wide row (`hub_queries.TOOLS`).
INDEX = """
DROP TABLE IF EXISTS tool; DROP TABLE IF EXISTS tool_rank;
CREATE TABLE tool(id INTEGER PRIMARY KEY, key TEXT UNIQUE, hub_count INT);
INSERT INTO tool(key, hub_count) SELECT s.key, count(DISTINCT CASE WHEN s.hub NOT IN
  (SELECT hub FROM junk_hub) THEN coalesce(k.cluster, s.hub) END)
  FROM entry_view s LEFT JOIN hub_cluster k ON k.hub = s.hub WHERE s.url != s.section_url
  GROUP BY s.key;
CREATE TABLE tool_rank(id INTEGER PRIMARY KEY, tool INT, multiplier REAL);
INSERT INTO tool_rank SELECT s.id, a.id, log10(coalesce(s.stars, 0) + 10) * log10(a.hub_count + 9)
  FROM entry_view s JOIN tool a ON a.key = s.key WHERE s.url != s.section_url;
CREATE VIRTUAL TABLE search USING fts5(name, description, section_path, content='entry_view',
  content_rowid='id', tokenize='porter unicode61');
INSERT INTO search(search) VALUES('rebuild');
INSERT INTO search(search) VALUES('optimize');
INSERT OR REPLACE INTO progress SELECT 'row_count', count(*) FROM entry;
"""
SECTION_SEPARATOR = " \u203a "  # joins section titles in `hub_text`; an escape avoids RUF001
COPY_MIN = 30  # tool rows; a shorter list is not compared
COPY_RATIO = 0.6  # a copy: this share of the smaller list is in the other
MEMBERSHIP = """
DROP TABLE IF EXISTS temp.hub_keys; DROP TABLE IF EXISTS temp.hub_sizes;
CREATE TEMP TABLE hub_keys AS SELECT DISTINCT hub, key FROM entry_view WHERE url != section_url;
CREATE TEMP TABLE hub_sizes AS SELECT hub, count(*) AS n FROM temp.hub_keys GROUP BY hub;
DELETE FROM temp.hub_keys WHERE hub IN (SELECT hub FROM temp.hub_sizes WHERE n < {minimum});
CREATE INDEX temp.hub_keys_key ON hub_keys(key, hub);
"""
PAIRS = (  # overlapping list pairs: common tools >= ratio x tool count of the smaller list
    "SELECT x.hub, y.hub FROM temp.hub_keys x JOIN temp.hub_keys y "
    "ON y.key = x.key AND x.hub < y.hub "
    "JOIN temp.hub_sizes sx ON sx.hub = x.hub JOIN temp.hub_sizes sy ON sy.hub = y.hub "
    "GROUP BY x.hub, y.hub HAVING count(*) >= ? * min(sx.n, sy.n)"
)
STARS = """
UPDATE entry SET stars = NULL;
CREATE TEMP TABLE cat(key TEXT PRIMARY KEY, stars INT);
INSERT OR IGNORE INTO cat SELECT lower(name), stars FROM k.repo;
UPDATE entry SET stars = (SELECT stars FROM temp.cat WHERE cat.key = entry.repo)
  WHERE repo IS NOT NULL;
"""


def copy_groups(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """Return copy clusters from the overlapping pairs (union-find).

    The result maps each hub to the smallest name in its cluster. A hub in no pair is absent."""
    parent: dict[str, str] = {}

    def root(hub: str) -> str:
        while parent.setdefault(hub, hub) != hub:
            hub = parent[hub]
        return hub

    for left, right in pairs:
        low, high = sorted((root(left), root(right)))
        parent[high] = low
    return {name: root(name) for name in list(parent)}


def group_copies(connection: sqlite3.Connection) -> int:
    """Find copy or translation lists at build time and store them in `hub_cluster`.

    The overlap rule decides, with no hand-written names. The independent hub count counts a
    cluster once. Return the number of clusters."""
    connection.executescript(MEMBERSHIP.format(minimum=COPY_MIN))
    groups = copy_groups(connection.execute(PAIRS, (COPY_RATIO,)).fetchall())
    connection.executescript(
        "DROP TABLE IF EXISTS hub_cluster; CREATE TABLE hub_cluster(hub TEXT PRIMARY KEY,"
        " cluster TEXT); DROP TABLE temp.hub_keys; DROP TABLE temp.hub_sizes;"
    )
    connection.executemany("INSERT INTO hub_cluster VALUES (?, ?)", groups.items())
    return len(set(groups.values()))


def mark_junk(connection: sqlite3.Connection) -> int:
    """Write the personal star dumps (`hub_text.is_star_dump`) to `junk_hub`.

    They stay out of the independent hub count. Return their number."""
    roots: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for hub, path, rows in connection.execute(
        "SELECT b.hub, b.path, count(*) FROM entry s JOIN section b ON b.id = s.section "
        "WHERE s.url != b.url GROUP BY b.id"
    ):
        roots[hub][(path or "").split(SECTION_SEPARATOR)[0]] += rows
    junk = [(name,) for name, counts in roots.items() if hub_text.is_star_dump(name, counts)]
    connection.executescript(
        "DROP TABLE IF EXISTS junk_hub; CREATE TABLE junk_hub(hub TEXT PRIMARY KEY);"
    )
    connection.executemany("INSERT INTO junk_hub VALUES (?)", junk)
    return len(junk)


def index_hubs(connection: sqlite3.Connection, catalog: pathlib.Path) -> str:
    """Add the stars (if there is a catalog), copy clusters, independent hub counts and FTS5.

    Return a summary line."""
    if catalog.is_file():
        connection.execute("ATTACH DATABASE ? AS k", (f"{catalog.resolve().as_uri()}?mode=ro",))
        connection.executescript(STARS)
    connection.create_function("key_of", 1, hub_text.key, deterministic=True)  # a changed rule
    connection.execute("UPDATE entry SET key = key_of(url)")  # applies in place
    clusters, junk = group_copies(connection), mark_junk(connection)
    connection.executescript(INDEX)
    connection.commit()
    rows, hub_count, tool_count, in_catalog, outside = connection.execute(
        "SELECT count(*), (SELECT count(*) FROM hub), (SELECT count(*) FROM tool), "
        "count(DISTINCT repo) FILTER (WHERE stars IS NOT NULL), "
        "count(DISTINCT repo) FILTER (WHERE repo IS NOT NULL AND stars IS NULL) FROM entry"
    ).fetchone()
    return (
        f"{rows} rows, {hub_count} hubs ({clusters} copy clusters, {junk} star dumps), "
        f"{tool_count} tools; repositories in the catalog {in_catalog}, "
        f"repositories outside the catalog {outside}"
    )
