"""Catalog layout: the full-text index takes its text from the rows (no copy of it), stays in step
with them, and finds what the earlier layout with its own copy found; files of that layout are
still read."""

import contextlib
import re
import sqlite3

import pytest

from builtalready.builders import catalog_builder
from builtalready.sources.local import catalog, catalog_names

ROWS = [  # id, name, description, topics, stars, license, language, push date, archived
    (1, "nathan-hoche/RepoSniffer", "Sniff git repos", None, 900, "mit", "Go", "2026-01-01", 0),
    (2, "a/sandbox-kit", "Process sandbox for Linux", "linux sandbox", 90, "mit", "Go", "2025", 0),
    (3, "b/linux.notes", None, "linux", 90000, "", "Python", "2026-01-01", 1),
    (4, "c/sniffer_tool", "Packet sniffer", "network", 50, None, None, "2024", 0),
]
# the layout before: an index with its own copy of the text (`search_content`)
OLD_LAYOUT = """
CREATE TABLE repo(id INTEGER PRIMARY KEY, name TEXT, description TEXT, topics TEXT, brew TEXT,
  stars INT, license TEXT, language TEXT, pushed_at TEXT, archived INT);
CREATE VIRTUAL TABLE search USING fts5(name, description, topics, brew,
  tokenize='porter unicode61');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
ATTACH DATABASE '{new}' AS new;
INSERT INTO repo SELECT id, name, description, topics, brew, stars, license, language, pushed_at,
  archived FROM new.repo;
INSERT INTO search(rowid, name, description, topics, brew) SELECT id, name,
  coalesce(description, ''), coalesce(topics, ''), coalesce(brew, '') FROM new.search_text;
"""


def _build(tmp_path):
    path = tmp_path / "catalog.db"
    catalog_builder.write(path, ROWS, {"c/sniffer_tool": "sniff"}, {"date": "2026-12-01"})
    return path


def _old_layout(tmp_path, new):
    path = tmp_path / "old.db"
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.executescript(OLD_LAYOUT.format(new=new))
        connection.commit()
    return path


def test_the_index_has_no_copy_and_matches_a_scan_of_the_rows(tmp_path):
    path = _build(tmp_path)
    with contextlib.closing(sqlite3.connect(path)) as connection:
        tables = {name for (name,) in connection.execute("SELECT name FROM sqlite_master")}
        assert "search_content" not in tables and {"repo", "search", "search_text"} <= tables
        connection.execute("INSERT INTO search(search, rank) VALUES('integrity-check', 1)")
        texts = connection.execute("SELECT * FROM search_text ORDER BY id").fetchall()
        assert texts[0][1] == "nathan hoche RepoSniffer nathan hoche Repo Sniffer"
        words = [set(re.findall(r"\w+", " ".join(filter(None, row[1:])).lower())) for row in texts]
        for term in ("linux", "sniffer", "repo", "hoche", "notes", "sniff"):
            found = connection.execute(
                "SELECT rowid FROM search WHERE search MATCH ? ORDER BY rowid", (f'"{term}"',)
            ).fetchall()
            expected = [(row[0],) for row, seen in zip(texts, words, strict=True) if term in seen]
            assert found == expected, term


def test_an_old_layout_file_is_still_read_and_gives_the_same_results(tmp_path, monkeypatch):
    new = _build(tmp_path)
    old = _old_layout(tmp_path, new)
    with contextlib.closing(sqlite3.connect(old)) as connection:
        assert connection.execute("SELECT count(*) FROM search_content").fetchone()[0] == len(ROWS)
    monkeypatch.setattr(catalog, "PAIR_MIN", 1)
    for path in (new, old):  # counts every row of the index
        assert catalog.sentence_pairs(["sandbox", "linux"], path) == [("sandbox", "linux")]
    searches = [
        lambda path: catalog.search_catalog([{"sniffer"}, {"linux"}], None, path),
        lambda path: catalog.search_catalog([{"sniff"}], "go", path, catalog.STARLESS),
        lambda path: catalog.search_topic("linux", None, path),
        lambda path: catalog_names.resolve_names(["reposniffer", "a/sandbox-kit"], [{"git"}], path),
    ]
    for search in searches:
        found = search(new)
        assert found and found == search(old)


def test_the_pair_strength_counts_rows_without_reading_the_text(tmp_path, monkeypatch):
    """The text view computes every name: a count over it took 0.6 s instead of 0.03 s."""
    path = _build(tmp_path)
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.execute("DROP VIEW search_text")
        connection.commit()
    monkeypatch.setattr(catalog, "PAIR_MIN", 1)
    assert catalog.sentence_pairs(["sandbox", "linux"], path) == [("sandbox", "linux")]


def test_a_build_that_fails_leaves_the_old_file_and_no_temporary_one(tmp_path, monkeypatch):
    output = tmp_path / "catalog.db"
    catalog_builder.write(output, ROWS, {}, {"date": "2026-01-01"})
    before = output.read_bytes()
    monkeypatch.setattr(catalog_builder, "INDEX", "INSERT INTO no_such_table VALUES (1);")
    with pytest.raises(sqlite3.OperationalError):
        catalog_builder.write(output, ROWS[:2], {}, {"date": "2026-02-02"})
    assert output.read_bytes() == before
    assert [path.name for path in tmp_path.iterdir()] == ["catalog.db"]
