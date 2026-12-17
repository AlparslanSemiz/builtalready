"""Builds the local catalog (`sources.catalog` reads it).

Source: the OSSInsight (PingCAP) GitHub repository dump on Hugging Face, `ossinsight/github-repos`
(ODC-BY, credit "OSSInsight (PingCAP)"). The dump is frozen, so the catalog is built once with
`builtalready build-catalog [--threshold 50]`. DuckDB is needed only here and is not a locked
dependency. It downloads its own `httpfs` extension and reads Hugging Face with its own client,
outside `infra.net` (this hand command is the only one with such traffic; the search uses none).
Steps: (1) filter the 29 Parquet files remotely (stars >= threshold, no forks, no deleted; only the
needed columns), one result file each in a work directory, an existing one is skipped so an
interrupted run resumes, with `WAIT` seconds per file and `BACKOFF` seconds after a 429 (the
anonymous Hugging Face limit; about 30 minutes); (2) join the topics from one file; (3) join the
Homebrew description by repository name; (4) write SQLite FTS5 (porter) to a temporary file and
move it into place.

The fresh catalog (`fresh`, `builtalready build-fresh-catalog`) holds repositories with at least 10
stars that the frozen catalog lacks (small tools born or grown after the dump), in the same schema
at `catalog.fresh_path()`. Source: the public read-only ClickHouse playground (`play`, no key),
table `github_repos_history`, timed snapshots of GitHub repository metadata (since 2024-06); the
last snapshot of each repository counts. It is read through `infra.net` in `FRESH_CHUNK` gzip TSV
parts split by name hash (about 1 minute, 110 MB). It is rebuilt completely every week, not
incrementally; `meta.last_snapshot` tells how fresh the source is."""

import argparse
import contextlib
import pathlib
import re
import sqlite3
import time
import urllib.parse
import zlib
from collections.abc import Collection, Iterable, Iterator
from datetime import UTC, datetime
from typing import Any

from builtalready.infra.net import Unavailable, fetch_bytes
from builtalready.sources import catalog, homebrew

DUMP = "hf://datasets/ossinsight/github-repos"
FILE_COUNT, WAIT, BACKOFF, TRIAL = 29, 45, 120, 4
sleep = time.sleep  # tests replace it with a fake
CHUNK = 50_000
# Threshold and address come from code (no user text); DuckDB table functions take no parameters.
FILTERS = (
    "COPY (SELECT repo_id, repo_name, description, primary_language AS language, "
    "license AS license, stars, is_archived AS archived, pushed_at "
    "FROM read_parquet('{address}') "
    "WHERE stars >= {threshold} AND NOT coalesce(is_fork, false) "
    "AND NOT coalesce(is_deleted, false)) "
    "TO '{target}' (FORMAT parquet)"
)
# Topics are collected only for the filtered repositories (SEMI JOIN), a small part of 71 M rows.
READ = (
    "WITH r AS (SELECT * FROM read_parquet('{filtered}/*.parquet', union_by_name=true)), "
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
    # DuckDB is not a locked dependency: it is there only under `uv run --with duckdb==…`.
    import duckdb  # type: ignore[import-not-found]  # noqa: PLC0415

    connection = duckdb.connect()
    connection.execute("INSTALL httpfs; LOAD httpfs; SET memory_limit='1500MB'; SET threads=4;")
    return connection, duckdb.Error


def filter_rows(
    connection: Any, work_dir: pathlib.Path, threshold: int, error: type[Exception]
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
                error,
            )
            temp.replace(target)
            sleep(WAIT)


def _attempt(connection: Any, query: str, error: type[Exception]) -> None:
    """Run the query; on a Hugging Face rate limit (429) wait `BACKOFF` seconds and try again.

    It tries at most `TRIAL` times."""
    for trial in range(TRIAL):
        try:
            connection.execute(query)
            return
        except error as failure:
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


def write(db: pathlib.Path, rows: Iterable[tuple], brew: dict[str, str], metadata: dict) -> int:
    """Write the rows (id, name, description, topics, stars, license, language, push, archived)
    to an FTS5 file; when it is complete, the temporary file replaces `db`. Return the row count."""
    temp = db.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    db.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with contextlib.closing(sqlite3.connect(temp)) as db_file:
        db_file.executescript(SCHEMA)
        for chunk in _parts(rows):
            repo = [
                (i, name, description, topics, brew.get(name.lower()), *remaining)
                for i, name, description, topics, *remaining in chunk
            ]
            db_file.executemany("INSERT INTO repo VALUES (?,?,?,?,?,?,?,?,?,?)", repo)
            db_file.executemany(
                "INSERT INTO search(rowid, name, description, topics, brew) VALUES (?,?,?,?,?)",
                [(r[0], name_text(r[1]), r[2] or "", r[3] or "", r[4] or "") for r in repo],
            )
            count += len(chunk)
        db_file.executemany("INSERT INTO meta VALUES (?, ?)", sorted(metadata.items()))
        db_file.commit()
        db_file.execute("INSERT INTO search(search) VALUES('optimize')")
        db_file.commit()
    temp.replace(db)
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


def _read(connection: Any, filtered: pathlib.Path) -> Iterator[tuple]:
    cursor = connection.execute(
        READ.format(filtered=filtered, topic=f"{DUMP}/github_repo_topics/*.parquet")
    )
    while chunk := cursor.fetchmany(CHUNK):
        yield from chunk


def main(argv: list[str] | None = None) -> None:
    """Command line: filter, join, write."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-catalog", description="Build the local catalog."
    )
    parser.add_argument("--threshold", type=int, default=50, help="minimum stars")
    parser.add_argument("--output", type=pathlib.Path, default=catalog.catalog_path())
    arg = parser.parse_args(argv)
    filtered = arg.output.parent / "filtered"
    connection, error = connect()
    filter_rows(connection, filtered, arg.threshold, error)
    brew, _ = homebrew.brew_index()
    metadata = {"sources": catalog.ATTRIBUTION, "url": DUMP, "threshold": str(arg.threshold)}
    metadata["date"] = datetime.now(UTC).date().isoformat()
    count = write(arg.output, _read(connection, filtered), brew_mapping(brew), metadata)
    print(f"{arg.output}: {count} repositories")


FRESH_ADDRESS = "https://play.clickhouse.com/?user=play&enable_http_compression=1&query="
FRESH_THRESHOLD, FRESH_CHUNK = 10, 8  # minimum stars; number of parts
FRESH_MAX, FRESH_ENABLED = 64 << 20, 256 << 20  # bytes of a part: compressed, unpacked
# Threshold and part come from code (int). TSVRaw has no escapes, so tabs and newlines are removed
# from the text. Aliases: d description, k topics, y stars, l license, lang language, p push date,
# a archived, f fork, z snapshot time.
FRESH_QUERY = (
    "SELECT full_name, substring(replaceRegexpAll(d, '[\t\n\r]', ' '), 1, 300), "
    "replaceRegexpAll(arrayStringConcat(k, ' '), '[\t\n\r]', ' '), y, l, lang, toString(p), "
    "toUInt8(a), toString(z) FROM (SELECT full_name, argMax(description, time) d, "
    "argMax(topics, time) k, argMax(stargazers_count, time) y, argMax(license_key, time) l, "
    "argMax(language, time) lang, toDate(argMax(pushed_at, time)) p, argMax(archived, time) a, "
    "argMax(fork, time) f, max(time) z FROM github_repos_history "
    "WHERE cityHash64(full_name) % {chunk_count} = {chunk} GROUP BY full_name) "
    "WHERE y >= {threshold} AND NOT f FORMAT TSVRaw"
)


def fresh_rows(text: str, in_catalog: Collection[str], metadata: dict[str, str]) -> Iterator[tuple]:
    """Turn TSV lines into catalog rows (name, description, topics, stars, license, language, push,
    archived).

    A repository that is already in the catalog and a malformed line are skipped. The latest
    snapshot time goes to `metadata["last_snapshot"]` (`write` stores it after the rows)."""
    for field in (row.split("\t") for row in text.splitlines()):
        if len(field) != 9 or not field[3].isdigit() or field[0].lower() in in_catalog:
            continue
        name, description, topics, stars, license_, language, push, archive, clock = field
        metadata["last_snapshot"] = max(metadata.get("last_snapshot", ""), clock)
        yield name, description, topics, int(stars), license_, language, push, archive == "1"


def _fresh_part(chunk: int, threshold: int) -> str:
    """Return the TSV body of one part, unpacked."""
    query = FRESH_QUERY.format(chunk_count=FRESH_CHUNK, chunk=int(chunk), threshold=int(threshold))
    address = FRESH_ADDRESS + urllib.parse.quote(query)
    body = fetch_bytes(address, {"Accept-Encoding": "gzip"}, FRESH_MAX)
    if body[:2] == b"\x1f\x8b":
        # gzip, unpacked with a limit: a compression bomb cannot eat memory
        opener = zlib.decompressobj(wbits=31)
        body = opener.decompress(body, FRESH_ENABLED)
        if opener.unconsumed_tail:
            raise Unavailable(f"unpacked fresh catalog part exceeds {FRESH_ENABLED >> 20} MB")
    return body.decode("utf-8", "replace")


def fresh(argv: list[str] | None = None) -> None:
    """Command line (`builtalready build-fresh-catalog`): download the parts, write the repositories
    that the catalog lacks."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-fresh-catalog", description="Build the fresh catalog."
    )
    parser.add_argument("--threshold", type=int, default=FRESH_THRESHOLD, help="minimum stars")
    parser.add_argument("--output", type=pathlib.Path, default=catalog.fresh_path())
    arg = parser.parse_args(argv)
    in_catalog = catalog.names()
    metadata = {
        "sources": catalog.FRESH_ATTRIBUTION,
        "url": FRESH_ADDRESS,
        "threshold": str(arg.threshold),
    }
    metadata["date"] = datetime.now(UTC).date().isoformat()
    rows = (
        s
        for p in range(FRESH_CHUNK)
        for s in fresh_rows(_fresh_part(p, arg.threshold), in_catalog, metadata)
    )
    count = write(arg.output, ((i, *s) for i, s in enumerate(rows, 1)), {}, metadata)
    print(
        f"{arg.output}: {count} repositories "
        f"(latest snapshot of the source {metadata.get('last_snapshot', '?')})"
    )


if __name__ == "__main__":
    main()
