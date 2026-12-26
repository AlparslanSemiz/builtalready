"""Builds and refreshes the hub index (`sources.local.hub_index` reads it): `builtalready build-hubs
[--hub NAME ...] [--requests 1500] [--stack-exchange 280] [--refresh]`.

The hub record is `hubs.toml`; only hubs with `status = "indexed"` are read (`hub_fetch`; Stack
Exchange: `stack_exchange`). Everything downloaded is untrusted data: it is only parsed
(`core.texts.hub_text`).

- The build runs in a copy (`<index>.build`) that replaces the index when it is done. The product
  reads the old index until then, and Ctrl-C, an unexpected error or a full disk leave it intact.
- Each downloaded part is committed to the copy, so the same command resumes an interrupted run
  (429, request budget, network error, Ctrl-C).
- A finished part is fetched again only if its repository was pushed after the day it was
  downloaded (`Part.push`; the weekly scan runs this command). `--refresh` fetches all parts of the
  selected hubs again, part by part, in place.
- At the end `hub_indexing` adds stars, copy clusters, star dumps, the count of independent hubs
  and FTS5.
- The download stops if the final file would exceed `SIZE_MAX`, and a file that exceeds it is not
  put in place."""

import argparse
import contextlib
import pathlib
import shutil
import sqlite3
import sys

from builtalready.builders import hub_cleanup, hub_fetch, hub_indexing, stack_exchange
from builtalready.infra import build_lock, errors
from builtalready.infra.files import DATA, read_toml
from builtalready.infra.net import Unavailable
from builtalready.sources.local import hub_index
from builtalready.sources.local.catalog import catalog_path

RECORD = DATA / "hubs.toml"
REQUEST = 1500  # awesome.ecosyste.ms requests per run
SIZE_MAX = 450 << 20  # bytes of the final file
COPY_SHARE = 64 << 20  # free bytes on top of the copy, for its growth and the FTS rebuild
# final file / rows without the index tables (FTS, `tool` and `tool_rank` add about 50 %)
GUESS = 1.5


def hubs(selected: list[str] | None = None, record: pathlib.Path = RECORD) -> list[dict]:
    """Return the indexed hubs of the record, or only the `selected` ones.

    An unknown name ends the run (exit code 2)."""
    everything = [hub for hub in read_toml(record)["hub"] if hub["status"] == "indexed"]
    if unknown := set(selected or []) - {hub["name"] for hub in everything}:
        errors.stop(f"no such indexed hub in hubs.toml: {', '.join(sorted(unknown))}")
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
            errors.stop(f"the index is not a regular file ({path}); check it by hand")
    target.parent.mkdir(parents=True, exist_ok=True)
    to_copy = target.is_file() and not copy.exists()
    needed = COPY_SHARE + (target.stat().st_size if to_copy else 0)
    if (free := shutil.disk_usage(target.parent).free) < needed:
        errors.stop(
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
        errors.stop(f"the index is not a regular file ({path}); check it by hand")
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
    list arrives, old parts that are not in it are deleted (`hub_cleanup`). Raise
    `hub_fetch.Stopped` on the budget, a 429 or the size limit."""
    done = dict(connection.execute("SELECT part, date FROM done").fetchall())
    parts = hub_fetch.chunks(hub, budget)
    notes = hub_cleanup.delete_unlisted(connection, hub["name"], {part.key for part in parts})
    for part in parts:
        if not refresh and is_current(part, done.get(part.key)):
            continue
        check_size(connection)
        if note := _download_part(connection, hub, part):
            notes.append(note)
    return notes


def _download_part(connection: sqlite3.Connection, hub: dict, part: hub_fetch.Part) -> str:
    """Read one part and commit its rows; return why it was skipped, or ""."""
    try:
        rows = part.read()
    except Unavailable as error:
        return f"{part.key}: {str(error)[:60]}"
    if not rows and hub_index.has_rows(connection, part.key):
        return f"{part.key}: the answer has no entries; the old ones stay"
    target = hub_index.Hub(part.hub, part.address, hub["name"], hub["license"])
    hub_index.write(connection, part.key, target, rows)
    connection.commit()
    return ""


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
        recorded = {entry["name"] for entry in hubs()}
        notes += hub_cleanup.delete_unrecorded(connection, recorded)
        summary = hub_indexing.index_hubs(connection, args.catalog)
    if not_placed := replace_file(copy, args.output):
        notes.append(not_placed)
    size = args.output.stat().st_size >> 20 if args.output.is_file() else 0
    return "\n".join(
        [*notes, f"{args.output}: {summary}; {budget.counter} awesome requests; {size} MB"]
    )


def _entry_counts(index: pathlib.Path, selected: list[str]) -> dict[str, int]:
    """How many entries of each selected hub the index has: a new list that gives none is no use."""
    with contextlib.closing(sqlite3.connect(index.resolve().as_uri(), uri=True)) as connection:
        query = (
            "SELECT count(*) FROM entry e JOIN section s ON s.id = e.section "
            "JOIN hub h ON h.name = s.hub WHERE h.record = ?"
        )
        return {name: connection.execute(query, (name,)).fetchone()[0] for name in selected}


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
    args = parser.parse_args(argv)
    try:
        print(build(args))
    except KeyboardInterrupt:
        print(
            "build-hubs: interrupted; the index in use is unchanged, "
            "the same command resumes from the copy",
            file=sys.stderr,
        )
        raise  # `setup` must not go on with its next step
    print(
        "Licenses are listed per hub in hubs.toml; "
        "the index stays on this machine and is not redistributed.",
        file=sys.stderr,
    )
    counts = _entry_counts(args.output, args.hub) if args.hub and args.output.is_file() else {}
    for name, count in counts.items():
        print(f"{name}: {count} entries")
    if empty := [name for name, count in counts.items() if not count]:
        sys.exit(f"build-hubs: no entries from {', '.join(empty)}; check its address and format")


if __name__ == "__main__":
    main()
