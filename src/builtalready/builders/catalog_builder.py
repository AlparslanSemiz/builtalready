"""Builds the local catalog (`sources.catalog` reads it).

Source: the OSSInsight (PingCAP) GitHub repository dump on Hugging Face, `ossinsight/github-repos`
(ODC-BY, credit "OSSInsight (PingCAP)"). The dump is frozen, so the catalog is built once with
`builtalready build-catalog [--threshold 50]`. DuckDB is needed only here and is not a locked
dependency. It downloads its own `httpfs` extension and reads Hugging Face with its own client,
outside `infra.net` (this hand command is the only one with such traffic; the search uses none).
Steps: (1) filter the 29 Parquet files remotely (`KEPT`: no forks, no deleted; stars >= threshold,
or a small repository that is alive; only the needed columns), one result file each in a work
directory, an existing one is skipped so an interrupted run resumes, with `WAIT` seconds per file
and `BACKOFF` seconds after a 429 (the anonymous Hugging Face limit; about 30 minutes); (2) join
the topics from one file; (3) join the Homebrew description by repository name; (4) write SQLite
FTS5 (porter) to a temporary file and move it into place; (5) write the small repositories
(`SMALL_STARS`+ stars, pushed since `SMALL_SINCE`, with a description) as TSV for the fresh
catalog."""

import argparse
import contextlib
import gzip
import pathlib
import re
import sqlite3
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from typing import Any

from builtalready.infra import paths
from builtalready.sources import catalog, homebrew

DUMP = "hf://datasets/ossinsight/github-repos"
FILE_COUNT, WAIT, BACKOFF, TRIAL = 29, 45, 120, 4
sleep = time.sleep  # tests replace it with a fake
CHUNK = 50_000
SMALL_STARS, SMALL_SINCE = 10, "2024-10-22"  # two years before the dump froze
# Threshold and address come from code (no user text); DuckDB table functions take no parameters.
KEPT = (
    "NOT coalesce(is_fork, false) AND NOT coalesce(is_deleted, false) AND (stars >= {threshold} "
    f"OR (stars >= {SMALL_STARS} AND pushed_at >= '{SMALL_SINCE}' AND length(description) > 0))"
)
FILTERS = (
    "COPY (SELECT repo_id, repo_name, description, primary_language AS language, "
    "license AS license, stars, is_archived AS archived, pushed_at "
    "FROM read_parquet('{address}') WHERE " + KEPT + ") "
    "TO '{target}' (FORMAT parquet)"
)
# Topics are collected only for the filtered repositories (SEMI JOIN), a small part of 71 M rows.
READ = (
    "WITH r AS (SELECT * FROM read_parquet('{filtered}/*.parquet', union_by_name=true) "
    "WHERE stars {range}), "
    "k AS (SELECT t.repo_id, string_agg(t.topic, ' ' ORDER BY t.topic) AS topics "
    "FROM read_parquet('{topic}') t SEMI JOIN r USING (repo_id) GROUP BY 1) "
    "SELECT r.repo_id, r.repo_name, r.description, k.topics, r.stars, r.license, r.language, "
    "CAST(r.pushed_at AS VARCHAR), r.archived FROM r LEFT JOIN k USING (repo_id)"
)
SCHEMA = """
CREATE TABLE repo(id INTEGER PRIMARY KEY, name TEXT, description TEXT, topics TEXT, brew TEXT,
  stars INT, license TEXT, language TEXT, pushed_at TEXT, archived INT);
CREATE VIRTUAL TABLE search USING fts5(name, description, topics, brew,
  tokenize='porter unicode61');
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
"""


def connect() -> tuple[Any, type[Exception]]:
    """Return a DuckDB connection (httpfs, 1.5 GB memory, 4 threads) and its error type."""
    # DuckDB comes with the `build` extra and is needed only here.
    import duckdb  # type: ignore[import-not-found]  # noqa: PLC0415

    connection = duckdb.connect()
    connection.execute("INSTALL httpfs; LOAD httpfs; SET memory_limit='1500MB'; SET threads=4;")
    return connection, duckdb.Error


def filter_rows(
    connection: Any, work_dir: pathlib.Path, threshold: int, error_type: type[Exception]
) -> None:
    """Filter the dump files one by one into `<work_dir>/<i>.parquet`; skip an existing file."""
    work_dir.mkdir(parents=True, exist_ok=True)
    for i in range(FILE_COUNT):
        target = work_dir / f"{i}.parquet"
        if not target.exists():
            address = f"{DUMP}/github_repos/github_repos-{i}.parquet"
            temp = target.with_suffix(".tmp")
            _attempt(
                connection,
                FILTERS.format(address=address, threshold=int(threshold), target=temp),
                error_type,
            )
            temp.replace(target)
            sleep(WAIT)


def _attempt(connection: Any, query: str, error_type: type[Exception]) -> None:
    """Run the query; on a Hugging Face rate limit (429) wait `BACKOFF` seconds and try again.

    It tries at most `TRIAL` times."""
    for trial in range(TRIAL):
        try:
            connection.execute(query)
            return
        except error_type as failure:
            if "429" not in str(failure) or trial == TRIAL - 1:
                raise
            sleep(BACKOFF)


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


def _read(connection: Any, filtered: pathlib.Path, stars: str) -> Iterator[tuple]:
    """The filtered rows with their topics; `stars` is a comparison such as `>= 50`."""
    topic = f"{DUMP}/github_repo_topics/*.parquet"
    cursor = connection.execute(READ.format(filtered=filtered, topic=topic, range=stars))
    while chunk := cursor.fetchmany(CHUNK):
        yield from chunk


def write_small(output: pathlib.Path, rows: Iterable[tuple]) -> int:
    """Write the small repositories as gzip TSV, the form of the fresh catalog's source
    (`fresh_builder.fresh_rows`); return their count."""
    temp, count = output.with_suffix(".tmp"), 0
    with gzip.open(temp, "wt", encoding="utf-8") as file:
        for _, name, description, topics, stars, license_key, language, pushed, archived in rows:
            texts = (" ".join(str(text or "").split()) for text in (description, topics))
            cells = (name, *texts, stars, license_key or "", language or "", (pushed or "")[:10])
            file.write("\t".join(map(str, (*cells, int(bool(archived)), catalog.FROZEN))) + "\n")
            count += 1
    temp.replace(output)
    return count


def main(argv: list[str] | None = None) -> None:
    """Command line: filter, join, write."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-catalog", description="Build the local catalog."
    )
    parser.add_argument("--threshold", type=int, default=50, help="minimum stars")
    parser.add_argument("--output", type=pathlib.Path, default=catalog.catalog_path())
    args = parser.parse_args(argv)
    filtered = args.output.parent / "filtered"
    connection, error_type = connect()
    filter_rows(connection, filtered, args.threshold, error_type)
    brew, _ = homebrew.brew_index()
    metadata = {"sources": catalog.ATTRIBUTION, "url": DUMP, "threshold": str(args.threshold)}
    metadata["date"] = datetime.now(UTC).date().isoformat()
    rows = _read(connection, filtered, f">= {args.threshold}")
    count = write(args.output, rows, brew_mapping(brew), metadata)
    small = paths.FILES["small-repositories"].path()
    small_count = write_small(small, _read(connection, filtered, f"< {args.threshold}"))
    print(f"{args.output}: {count} repositories; {small}: {small_count} small ones")


if __name__ == "__main__":
    main()
