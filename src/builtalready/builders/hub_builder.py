"""Builds and refreshes the hub index (`sources.local.hub_index`).

One resumable command: `builtalready build-hubs [--hub NAME ...] [--requests 1500]
[--stack-exchange 280] [--refresh]`. The hub record is `hubs.toml`; only hubs with
`status = "indexed"` are read (`hub_fetch`; Stack Exchange: `stack_exchange`).

The build runs in a copy (`<index>.build`) and replaces the index when it is done (rename). The
product keeps reading the old index during the build, and Ctrl-C, an unexpected error or a full
disk leave it intact. Each downloaded part is written to the copy and committed, so an
interrupted run (429, request budget, network error, Ctrl-C) resumes from the copy with the same
command. The build is incremental: a finished part is fetched again only if its repository was
pushed after the day it was downloaded (`Part.push`; the weekly scan runs this command).
`--refresh` fetches all parts of the selected hubs again, part by part, in place. At the end the
index is built (`hub_indexing`: stars, copy clusters, star dumps, independent hub count, FTS5).
The download stops if the final file would exceed `SIZE_MAX`, and a file that exceeds it is not
put in place. Everything downloaded is untrusted data: it is only parsed (`core.texts.hub_text`)."""

import argparse
import contextlib
import json
import pathlib
import shutil
import sqlite3
import sys

from builtalready.builders import hub_fetch, hub_indexing, stack_exchange
from builtalready.infra import build_lock
from builtalready.infra.files import DATA, read_toml
from builtalready.infra.net import Unavailable
from builtalready.sources.local import hub_index
from builtalready.sources.local.catalog import catalog_path

RECORD = DATA / "hubs.toml"
REQUEST, SIZE_MAX = 1500, 450 << 20  # awesome.ecosyste.ms requests per run; bytes of the last file
COPY_SHARE = 64 << 20  # free bytes on top of the copy, for its growth and the FTS rebuild
DELETION_SHARE = (
    0.5  # if a hub loses more than this share of its parts at once, the selection is broken
)
GUESS = (
    1.5  # last file / rows without the index tables (FTS, `tool` and `tool_rank` add about 50 %)
)


def hubs(selected: list[str] | None = None, record: pathlib.Path = RECORD) -> list[dict]:
    """Return the indexed hubs of the record, or only the `selected` ones.

    An unknown name raises `SystemExit`."""
    everything = [hub for hub in read_toml(record)["hub"] if hub["status"] == "indexed"]
    if unknown := set(selected or []) - {hub["name"] for hub in everything}:
        raise SystemExit(f"no such indexed hub in hubs.toml: {', '.join(sorted(unknown))}")
    return [hub for hub in everything if not selected or hub["name"] in selected]


def copy_path(target: pathlib.Path) -> pathlib.Path:
    """Return the copy that the build writes to: `<index>.build` (an interrupted run resumes it)."""
    return target.with_name(target.name + ".build")


def prepare_copy(target: pathlib.Path) -> pathlib.Path:
    """Prepare the copy and return its path.

    A half-built copy is used as it is (resume). Otherwise the index is copied under a temporary
    name and renamed, so no half copy stays. If the free space does not suffice for the copy (with
    `COPY_SHARE`), exit before starting. A symlink or an irregular file is never written to."""
    copy = copy_path(target)
    for path in (target, copy):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SystemExit(f"the index is not a regular file ({path}); check it by hand")
    target.parent.mkdir(parents=True, exist_ok=True)
    to_copy = target.is_file() and not copy.exists()
    needed = COPY_SHARE + (target.stat().st_size if to_copy else 0)
    if (free := shutil.disk_usage(target.parent).free) < needed:
        raise SystemExit(
            f"only {free >> 20} MB free on disk, the build needs about {needed >> 20} MB "
            f"({target.parent}); free some space or build on another disk with --output"
        )
    if to_copy:
        temp = target.with_name(target.name + ".build.writing")
        try:
            shutil.copyfile(target, temp)
            temp.replace(copy)
        finally:
            temp.unlink(missing_ok=True)
    return copy


def open_copy(path: pathlib.Path) -> sqlite3.Connection:
    """Open the copy for writing; a symlink or an irregular file is refused.

    The index tables (FTS, `tool`, `tool_rank`, copy clusters) are dropped: the end of the run
    builds them again, and the size estimate stays right."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SystemExit(f"the index is not a regular file ({path}); check it by hand")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path.resolve().as_uri(), uri=True)
    connection.executescript(
        hub_index.SCHEMA + "DROP TABLE IF EXISTS search; DROP TABLE IF EXISTS tool; "
        "DROP TABLE IF EXISTS tool_rank; DROP TABLE IF EXISTS hub_cluster; "
        "DROP TABLE IF EXISTS junk_hub;"
    )
    return connection


def check_size(connection: sqlite3.Connection) -> None:
    """Raise `hub_fetch.Stopped` if the final file would exceed `SIZE_MAX`.

    The size is estimated from the used pages (`GUESS` allows for the index tables). Pages freed
    by a refresh are reused and not counted."""
    pages, free, page_size = (
        connection.execute(f"PRAGMA {pragma}").fetchone()[0]
        for pragma in ("page_count", "freelist_count", "page_size")
    )
    if (pages - free) * page_size * GUESS > SIZE_MAX:
        raise hub_fetch.Stopped(f"the index would exceed {SIZE_MAX >> 20} MB")


def replace_file(copy: pathlib.Path, target: pathlib.Path) -> str:
    """Put the finished copy in place of the index and return a note, or "" if all is well.

    `os.replace` lets a process that reads the index keep reading the old file. A copy above
    `SIZE_MAX` is not put in place."""
    if (size := copy.stat().st_size) > SIZE_MAX:
        return (
            f"the index is {size >> 20} MB, the limit is {SIZE_MAX >> 20} MB: not put in place, "
            f"the old index stays in use ({copy} is kept; narrow the hub selection or review "
            "the limit)"
        )
    copy.replace(target)
    return ""


def is_current(part: hub_fetch.Part, downloaded: str | None) -> bool:
    """Tell whether the part is finished and its repository was pushed before the download day.

    If the push date is unknown, a finished part counts as current."""
    return downloaded is not None and not (part.push and part.push[:10] >= downloaded)


def collect(
    connection: sqlite3.Connection, hub: dict, budget: hub_fetch.Budget, refresh: bool = False
) -> list[str]:
    """Download and write the parts of a hub that are not current (all of them with `refresh`).

    Return the notes of the skipped parts: a part that cannot be fetched is skipped, and one that
    had rows and now has none (a changed format, an error page) keeps them. When the part
    list arrives, old parts that are not in it are deleted (`delete_stale`: a list that dropped
    from the selection, left its family or was deleted). Raise `hub_fetch.Stopped` on the budget,
    a 429 or the size limit."""
    skipped, done = [], dict(connection.execute("SELECT part, date FROM done").fetchall())
    parts = hub_fetch.chunks(hub, budget)
    if (deleted := delete_stale(connection, [hub["name"]], {item.key for item in parts})) < 0:
        skipped.append(
            f"{hub['name']}: the selection is empty or shrank too much; old parts were not deleted"
        )
    elif deleted:
        skipped.append(
            f"{hub['name']}: stale parts deleted: {deleted} "
            "(dropped from the selection or the source)"
        )
    for part in parts:
        if not refresh and is_current(part, done.get(part.key)):
            continue
        check_size(connection)
        try:
            rows = part.read()
        except Unavailable as error:
            skipped.append(f"{part.key}: {str(error)[:60]}")
            continue
        if not rows and hub_index.has_rows(connection, part.key):
            skipped.append(f"{part.key}: the answer has no entries; the old ones stay")
            continue
        hub_index.write(
            connection,
            part.key,
            hub_index.Hub(part.hub, part.address, hub["name"], hub["license"]),
            rows,
        )
        connection.commit()
    return skipped


def delete_stale(
    connection: sqlite3.Connection, records: list[str], remaining: set[str] | None = None
) -> int:
    """Delete the parts of the hubs of `records` (names in the hub record) that are not in
    `remaining`, and return how many were deleted.

    Without `remaining` all their parts go (a hub that left the record or was dropped). The
    change is committed. If the share to delete is above `DELETION_SHARE`, the selection counts
    as broken (an empty or cut answer): nothing is deleted and -1 is returned."""
    parts = {
        key
        for (key,) in connection.execute(
            "SELECT DISTINCT b.part FROM section b JOIN hub h ON h.name = b.hub "
            "WHERE h.record IN (SELECT value FROM json_each(?))",
            (json.dumps(records),),
        )
    }
    deleted = sorted(parts - (remaining or set()))
    if remaining is not None and len(deleted) > len(parts) * DELETION_SHARE:
        return -1
    for part in deleted:
        hub_index.delete_part(connection, part)
    connection.execute(
        "DELETE FROM hub WHERE record IN (SELECT value FROM json_each(?)) "
        "AND name NOT IN (SELECT hub FROM section)",
        (json.dumps(records),),
    )
    connection.commit()
    return len(deleted)


def _collect_hub(
    connection: sqlite3.Connection, hub: dict, budget: hub_fetch.Budget, args: argparse.Namespace
) -> list[str]:
    """Collect one hub. A stop (budget, 429, network) does not stop the other hubs; it becomes a
    note."""
    try:
        if hub["form"] == "stack-exchange":
            check_size(connection)  # a run adds at most about 280 pages
            stack_hub = hub_index.Hub(stack_exchange.HUB, hub["url"], hub["name"], hub["license"])
            return [stack_exchange.download(connection, args.stack_exchange, stack_hub)]
        return collect(connection, hub, budget, args.refresh)
    except (hub_fetch.Stopped, Unavailable) as error:
        return [
            f"{hub['name']}: stopped ({type(error).__name__}: {str(error)[:80]}); "
            "run the same command to resume"
        ]


def build(args: argparse.Namespace) -> str:
    """Download into the copy (resumable), index it, put it in place and return the summary.

    A hub that stops (budget, 429, network) becomes a note, and the index is still built. Ctrl-C
    and an unexpected error leave the copy: the index in use stays as it is and the next run
    resumes. Two builds at once would write to the same copy: the second one stops."""
    with build_lock.only_one(args.output):
        return _build(args)


def _build(args: argparse.Namespace) -> str:
    selected = hubs(args.hub)
    copy = prepare_copy(args.output)
    with contextlib.closing(open_copy(copy)) as connection:
        budget, notes = hub_fetch.Budget(args.requests), []
        for hub in selected:
            notes += _collect_hub(connection, hub, budget, args)
        recorded = {entry["name"] for entry in hubs()}  # a hub that left the record keeps no rows
        unrecorded = [
            record
            for (record,) in connection.execute("SELECT DISTINCT record FROM hub")
            if record not in recorded
        ]
        if deleted := delete_stale(connection, unrecorded):
            notes.append(f"hub not in the registry: stale parts deleted: {deleted}")
        summary = hub_indexing.index_hubs(connection, args.catalog)
    if not_placed := replace_file(copy, args.output):
        notes.append(not_placed)
    size = args.output.stat().st_size >> 20 if args.output.is_file() else 0
    return "\n".join(
        [*notes, f"{args.output}: {summary}; {budget.counter} awesome requests; {size} MB"]
    )


def main(argv: list[str] | None = None) -> None:
    """Command line: download (resumable), index, print the attribution note."""
    parser = argparse.ArgumentParser(
        prog="builtalready build-hubs", description="Build the hub index."
    )
    parser.add_argument("--hub", action="append", help="only this hub (repeatable)")
    parser.add_argument(
        "--requests", type=int, default=REQUEST, help="awesome.ecosyste.ms request limit"
    )
    parser.add_argument(
        "--stack-exchange",
        type=int,
        default=stack_exchange.DAILY_MAX,
        help="Stack Exchange requests",
    )
    parser.add_argument("--refresh", action="store_true", help="download the selected hubs again")
    parser.add_argument("--output", type=pathlib.Path, default=hub_index.index_path())
    parser.add_argument("--catalog", type=pathlib.Path, default=catalog_path())
    try:
        print(build(parser.parse_args(argv)))
    except KeyboardInterrupt:
        sys.exit(
            "build-hubs: interrupted; the index in use is unchanged, "
            "the same command resumes from the copy"
        )
    print(
        "Licenses are listed per hub in hubs.toml; "
        "the index stays on this machine and is not redistributed.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
