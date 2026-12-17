"""Builds the local catalog (`sources.catalog` reads it): `builtalready build-catalog`.

The rows come from the file of `builders.repositories` (the frozen OSSInsight dump); those with at
least `repositories.MAIN_STARS` stars go into an SQLite FTS5 file (porter), joined with the Homebrew
description by repository name. It is written to a temporary file and moved into place. The smaller
ones go into the fresh catalog (`fresh_builder`)."""

import argparse
import contextlib
import pathlib
import re
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime

from builtalready.builders import repositories
from builtalready.sources import catalog, homebrew

CHUNK = 50_000
SCHEMA = """
CREATE TABLE repo(id INTEGER PRIMARY KEY, name TEXT, description TEXT, topics TEXT, brew TEXT,
  stars INT, license TEXT, language TEXT, pushed_at TEXT, archived INT);
CREATE VIRTUAL TABLE search USING fts5(name, description, topics, brew,
  tokenize='porter unicode61');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""


def name_text(name: str) -> str:
    """Return the text to search for a name: "owner repo" and the camelCase split.

    RepoSniffer becomes "Repo Sniffer"."""
    plain = re.sub(r"[/_.-]", " ", name)
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", plain)
    return plain if split == plain else f"{plain} {split}"


def brew_mapping(records: Iterable[list]) -> dict[str, str]:
    """Map the repository name (lower case) to its description from the Homebrew records.

    A record is (name, description, repository, install, kind)."""
    described: dict[str, str] = {}
    for name, description, repo, *_ in records:
        if repo:
            key = repo.lower()
            described[key] = f"{described.get(key, '')} {name.split()[0]} {description}".strip()
    return described


def write(output: pathlib.Path, rows: Iterable[tuple], brew: dict[str, str], metadata: dict) -> int:
    """Write the rows (id, name, description, topics, stars, license, language, push, archived)
    to an FTS5 file; when it is complete, the temporary file replaces `output`. Return the row
    count."""
    temp = output.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with contextlib.closing(sqlite3.connect(temp)) as connection:
        connection.executescript(SCHEMA)
        for chunk in _parts(rows):
            repo = [
                (repo_id, name, description, topics, brew.get(name.lower()), *remaining)
                for repo_id, name, description, topics, *remaining in chunk
            ]
            connection.executemany("INSERT INTO repo VALUES (?,?,?,?,?,?,?,?,?,?)", repo)
            connection.executemany(
                "INSERT INTO search(rowid, name, description, topics, brew) VALUES (?,?,?,?,?)",
                [
                    (row[0], name_text(row[1]), row[2] or "", row[3] or "", row[4] or "")
                    for row in repo
                ],
            )
            count += len(chunk)
        connection.executemany("INSERT INTO meta VALUES (?, ?)", sorted(metadata.items()))
        connection.commit()
        connection.execute("INSERT INTO search(search) VALUES('optimize')")
        connection.commit()
    temp.replace(output)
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
