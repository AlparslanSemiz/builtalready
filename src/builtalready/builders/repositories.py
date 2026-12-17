"""The repositories of the frozen OSSInsight dump in one file (`repositories.tsv.gz`, 1.3 million
rows, 95 MB): the source of the main catalog and, for the small ones, of the fresh catalog.

Source: the OSSInsight (PingCAP) GitHub repository dump on Hugging Face, `ossinsight/github-repos`
(ODC-BY, credit "OSSInsight (PingCAP)"). The dump is frozen, so the file never changes. `ensure`
downloads it from the data release of builtalready and checks its SHA-256. Anyone can make the
same file from the dump with `builtalready build-repositories` (about 30 minutes): DuckDB (extra
`build`) filters the 29 Parquet files remotely with its own client, outside `infra.net`, one result
file each in a work directory, so that an interrupted run resumes (`WAIT` seconds per file,
`BACKOFF` seconds after a 429 of Hugging Face), and joins the topics.

Kept (`KEPT`): no forks, not deleted, and at least `MAIN_STARS` stars, or at least `SMALL_STARS`
stars with a description and a push since `SMALL_SINCE`."""

import argparse
import gzip
import hashlib
import pathlib
import time
from collections.abc import Iterable, Iterator
from typing import Any

from builtalready.infra import errors, github_cli, paths
from builtalready.infra.net import Unavailable, fetch_bytes
from builtalready.infra.process import ProcessError, ProcessTimeout

REPOSITORY, RELEASE, FILE = "AlparslanSemiz/builtalready", "data-2026-10-22", "repositories.tsv.gz"
SHA256 = "SHA"
SIZE_MAX, DOWNLOAD_TIMEOUT = 200 << 20, 1800  # bytes; seconds
MAIN_STARS, SMALL_STARS = 50, 10
SMALL_SINCE = "2024-10-22"  # two years before the dump froze
DUMP = "hf://datasets/ossinsight/github-repos"
FILE_COUNT, WAIT, BACKOFF, TRIAL = 29, 45, 120, 4
sleep = time.sleep  # tests replace it with a fake
CHUNK = 50_000
# Limits and address come from code (no user text); DuckDB table functions take no parameters.
KEPT = (
    f"NOT coalesce(is_fork, false) AND NOT coalesce(is_deleted, false) AND (stars >= {MAIN_STARS} "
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
    "WITH r AS (SELECT * FROM read_parquet('{filtered}/*.parquet', union_by_name=true)), "
    "k AS (SELECT t.repo_id, string_agg(t.topic, ' ' ORDER BY t.topic) AS topics "
    "FROM read_parquet('{topic}') t SEMI JOIN r USING (repo_id) GROUP BY 1) "
    "SELECT r.repo_id, r.repo_name, r.description, k.topics, r.stars, r.license, r.language, "
    "CAST(r.pushed_at AS VARCHAR), r.archived FROM r LEFT JOIN k USING (repo_id) "
    "ORDER BY r.repo_id"
)


def ensure() -> pathlib.Path:
    """The file, downloaded if it is missing; if it cannot be had, the run ends and says why."""
    path = paths.FILES["repositories"].path()
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".part")
    print(f"builtalready: downloading {FILE} (95 MB)", flush=True)
    try:
        _download(temp)
    except Unavailable as error:
        errors.stop(
            f"could not download {FILE} ({error}); make it yourself: builtalready "
            "build-repositories (30 minutes, needs the extra `build`)"
        )
    if hashlib.sha256(temp.read_bytes()).hexdigest() != SHA256:
        temp.unlink()
        errors.stop(f"the downloaded {FILE} is not the published file (SHA-256 differs)")
    temp.replace(path)
    return path


def _download(target: pathlib.Path) -> None:
    """With `gh` if it is logged in (it can also read a private copy), else over HTTPS."""
    command = ["release", "download", RELEASE, "--repo", REPOSITORY, "--pattern", FILE]
    if github_cli.is_installed():
        try:
            github_cli.gh(*command, "--clobber", "--output", str(target), timeout=DOWNLOAD_TIMEOUT)
        except (ProcessError, ProcessTimeout, OSError):
            target.unlink(missing_ok=True)
        else:
            return
    url = f"https://github.com/{REPOSITORY}/releases/download/{RELEASE}/{FILE}"
    target.write_bytes(fetch_bytes(url, max_=SIZE_MAX))


def rows(path: pathlib.Path, main_part: bool) -> Iterator[tuple]:
    """The rows (id, name, description, topics, stars, license, language, push, archived) of the
    main catalog, or of the small repositories."""
    with gzip.open(path, "rt", encoding="utf-8", newline="\n") as file:
        for line in file:
            number, name, description, topics, stars, *facts, archived = line[:-1].split("\t")
            if (int(stars) >= MAIN_STARS) == main_part:
                yield (int(number), name, description, topics, int(stars), *facts, archived == "1")


def write(output: pathlib.Path, found: Iterable[tuple]) -> int:
    """Write the rows as gzip TSV, the same bytes for the same rows; return their count."""
    temp, count = output.with_suffix(".part"), 0
    with temp.open("wb") as raw, gzip.GzipFile("", "wb", 9, raw, 0) as file:
        for number, name, description, topics, stars, *labels, pushed, archived in found:
            texts = [" ".join(str(text or "").split()) for text in (description, topics)]
            facts = [*(label or "" for label in labels), (pushed or "")[:10], int(bool(archived))]
            cells = map(str, (number, name, *texts, stars, *facts))
            file.write(("\t".join(cells) + "\n").encode())
            count += 1
    temp.replace(output)
    return count


def connect() -> tuple[Any, type[Exception]]:
    """Return a DuckDB connection (httpfs, 1.5 GB memory, 4 threads) and its error type."""
    # DuckDB comes with the `build` extra and is needed only here.
    import duckdb  # type: ignore[import-not-found]  # noqa: PLC0415

    connection = duckdb.connect()
    connection.execute("INSTALL httpfs; LOAD httpfs; SET memory_limit='1500MB'; SET threads=4;")
    return connection, duckdb.Error


def filter_rows(connection: Any, work_dir: pathlib.Path, error_type: type[Exception]) -> None:
    """Filter the dump files one by one into `<work_dir>/<i>.parquet`; skip an existing file."""
    work_dir.mkdir(parents=True, exist_ok=True)
    for i in range(FILE_COUNT):
        target = work_dir / f"{i}.parquet"
        if not target.exists():
            address = f"{DUMP}/github_repos/github_repos-{i}.parquet"
            temp = target.with_suffix(".tmp")
            _attempt(
                connection,
                FILTERS.format(address=address, target=temp),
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


def _read(connection: Any, filtered: pathlib.Path) -> Iterator[tuple]:
    """The filtered rows with their topics, by id."""
    topic = f"{DUMP}/github_repo_topics/*.parquet"
    cursor = connection.execute(READ.format(filtered=filtered, topic=topic))
    while chunk := cursor.fetchmany(CHUNK):
        yield from chunk


def main(argv: list[str] | None = None) -> None:
    """Command line (`builtalready build-repositories`): filter the dump, join, write."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-repositories",
        description="Make repositories.tsv.gz from the dump instead of downloading it.",
    )
    parser.add_argument("--output", type=pathlib.Path, default=paths.FILES["repositories"].path())
    args = parser.parse_args(argv)
    filtered = args.output.parent / "filtered"
    connection, error_type = connect()
    filter_rows(connection, filtered, error_type)
    count = write(args.output, _read(connection, filtered))
    print(f"{args.output}: {count} repositories")


if __name__ == "__main__":
    main()
