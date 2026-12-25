"""Builds the local catalog (`sources.local.catalog` reads it): `builtalready build-catalog`.

The rows come from the file of `builders.repositories` (the frozen OSSInsight dump); those with at
least `repositories.MAIN_STARS` stars go into an SQLite FTS5 file (porter), joined with the Homebrew
description by repository name. It is written to a temporary file and moved into place. The smaller
ones go into the fresh catalog (`fresh_builder`).

The index keeps no copy of the text: it is an FTS5 external-content table over the view
`search_text` of `repo`, built once with `rebuild` after the rows. The file is written once and then
only read, so index and rows cannot get out of step; whoever changes `repo` later must run
`rebuild` (a plain UPDATE or DELETE leaves the index stale). Files built before this layout keep
their own copy (`search_content`) and are read by the same queries."""

import argparse
import contextlib
import pathlib
import re
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime

from builtalready.builders import repositories
from builtalready.infra import build_lock
from builtalready.sources.local import catalog
from builtalready.sources.registries import homebrew

CHUNK = 50_000
# The searched name is "owner repo" (separators as spaces) and, if it differs, the camelCase split
# ("Repo Sniffer"), which SQL cannot compute: `name_split` stores it, else NULL.
SCHEMA = """
CREATE TABLE repo(id INTEGER PRIMARY KEY, name TEXT, description TEXT, topics TEXT, brew TEXT,
  stars INT, license TEXT, language TEXT, pushed_at TEXT, archived INT, name_split TEXT);
CREATE VIEW search_text AS SELECT id, replace(replace(replace(replace(name, '/', ' '), '_', ' '),
  '.', ' '), '-', ' ') || coalesce(' ' || name_split, '') AS name, description, topics, brew
  FROM repo;
CREATE VIRTUAL TABLE search USING fts5(name, description, topics, brew, content='search_text',
  content_rowid='id', tokenize='porter unicode61');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""
INDEX = """
INSERT INTO search(search) VALUES('rebuild');
INSERT INTO search(search) VALUES('optimize');
"""


def name_split(name: str) -> str | None:
    """Return the camelCase split of the name with separators as spaces, or None if it is the
    same: "nathan-hoche/RepoSniffer" gives "nathan hoche Repo Sniffer"."""
    plain = re.sub(r"[/_.-]", " ", name)
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", plain)
    return None if split == plain else split


def brew_mapping(records: Iterable[list]) -> dict[str, str]:
    """Map the repository name (lower case) to its description from the Homebrew records.

    A record is (name, description, repository, installs, kind, source package)."""
    described: dict[str, str] = {}
    for name, description, repo, *_ in records:
        if repo:
            key = repo.lower()
            described[key] = f"{described.get(key, '')} {name.split()[0]} {description}".strip()
    return described


def write(output: pathlib.Path, rows: Iterable[tuple], brew: dict[str, str], metadata: dict) -> int:
    """Write the rows (id, name, description, topics, stars, license, language, push, archived)
    to an FTS5 file and index them; when it is complete, the temporary file replaces `output`.
    A build that fails (a full disk while the index is written) leaves `output` as it was and no
    temporary file of several hundred megabytes behind. Return the row count."""
    temp = output.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    try:
        with contextlib.closing(sqlite3.connect(temp)) as connection:
            connection.executescript(SCHEMA)
            for chunk in _parts(rows):
                repo = [
                    (repo_id, name, text, topics, brew.get(name.lower()), *rest, name_split(name))
                    for repo_id, name, text, topics, *rest in chunk
                ]
                connection.executemany("INSERT INTO repo VALUES (?,?,?,?,?,?,?,?,?,?,?)", repo)
                count += len(chunk)
            connection.executemany("INSERT INTO meta VALUES (?, ?)", sorted(metadata.items()))
            connection.commit()
            connection.executescript(INDEX)
            connection.commit()
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return count


def _parts(rows: Iterable[tuple]) -> Iterator[list[tuple]]:
    chunk: list[tuple] = []
    for row in rows:
        chunk.append(row)
        if len(chunk) == CHUNK:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def main(argv: list[str] | None = None) -> None:
    """Command line: get the rows, join, write."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-catalog", description="Build the local catalog."
    )
    parser.add_argument("--output", type=pathlib.Path, default=catalog.catalog_path())
    args = parser.parse_args(argv)
    with build_lock.only_one(args.output):  # before the download, which has a fixed place
        source = repositories.ensure()
        brew, _ = homebrew.brew_index()
        metadata = {
            "sources": catalog.ATTRIBUTION,
            "url": repositories.DUMP,
            "threshold": str(repositories.MAIN_STARS),
            "date": datetime.now(UTC).date().isoformat(),
        }
        rows = repositories.rows(source, main_part=True)
        count = write(args.output, rows, brew_mapping(brew), metadata)
    print(f"{args.output}: {count} repositories")


if __name__ == "__main__":
    main()
