"""`builtalready setup` builds or updates the local data files in order; `builtalready status` shows
which ones exist, how old and how big they are, and whether the model CLIs and `gh` are available.
The builders themselves live in `builtalready.builders`."""

import importlib
import importlib.util
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from builtalready.core.safe_text import sanitize
from builtalready.infra import (
    command_line,
    concurrency,
    config,
    errors,
    github_cli,
    paths,
    process_tree,
)
from builtalready.infra.process import ProcessError, ProcessTimeout
from builtalready.llm import gemini_cli, limits, routing
from builtalready.sources.local import catalog, embeddings

WINDOWS_NOTE = (
    "Windows: there is no sandbox, so Claude gets no web tools (the web search runs with Codex "
    "only); a model CLI installed as a .cmd file (npm) gets no argument that cmd.exe could read "
    "as a command, so Claude and Antigravity need their .exe builds; WSL 2 runs everything"
)


class Step(NamedTuple):
    """One build step: data file, builder, its size on the disk and what else it costs (for
    `--dry-run`), the extra it needs, and whether it runs every time."""

    file: str
    module: str
    megabytes: int  # rounded, measured in December 2026
    note: str = ""
    package: str = ""
    extra: str = ""
    always: bool = False


STEPS = (  # downloads first: the search gets better with every finished step
    Step("catalog", "builtalready.builders.catalog_builder", 460, "with repositories.tsv.gz"),
    Step(  # on request; it resumes an interrupted run and ends at once when nothing is missing
        "embeddings",
        "builtalready.builders.embedding_builder",
        230,
        "a download",
        "fastembed",
        "embeddings",
        always=True,
    ),
    Step(
        "fresh-catalog", "builtalready.builders.fresh_builder", 460, "about 1 minute", always=True
    ),
    Step(
        "hubs",
        "builtalready.builders.hub_builder",
        345,
        "about 30 minutes the first time; you can search meanwhile",
        always=True,
    ),
    Step("needs", "builtalready.builders.needs_builder", 65),  # joined with catalog and hubs
)


def plan(renew: bool, embeddings: bool, exists: Callable[[str], bool]) -> list[Step]:
    """The steps to run: incremental ones always, the others when missing or with `--renew`;
    embeddings only on request."""
    return [
        step
        for step in STEPS
        if (step.file != "embeddings" or embeddings)
        and (step.always or renew or not exists(step.file))
    ]


def setup(argv: Sequence[str]) -> None:
    """Run the plan. A step that fails is named and the others still run (one that needs its file
    says so itself); the exit code is 2 then."""
    parser = command_line.Parser(
        prog="builtalready setup", description="Build or update the local data files."
    )
    parser.add_argument("--renew", action="store_true", help="rebuild the files that already exist")
    parser.add_argument(
        "--embeddings",
        action="store_true",
        help="also build the semantic index (search by meaning, quick and deep)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="only print the plan: what each file is for, size, place",
    )
    args = parser.parse_args(argv)
    steps = plan(args.renew, args.embeddings, lambda name: paths.FILES[name].path().exists())
    print("builtalready setup: " + " → ".join(planned.file for planned in steps))
    if args.dry_run:
        _print_plan(steps)
        return
    for step in steps:  # before the first one: a build takes minutes
        _check_extra(step)
    print("builtalready setup: you can search while it runs; every finished step helps", flush=True)
    if failed := [step.file for step in steps if not _build(step)]:
        errors.stop(f"not built: {', '.join(failed)}; run `builtalready setup` again later")


def _print_plan(steps: list[Step]) -> None:
    """What each step is for, its size, its time where it is known, and its place."""
    for step in steps:
        file = paths.FILES[step.file]
        cost = f"about {step.megabytes} MB" + (f", {step.note}" if step.note else "")
        if file.path().exists():
            cost = "is there; only what is new is fetched"
        print(f"\n{step.file}: {file.description}\n  {cost}\n  {file.path()}")
    kept = [step for step in STEPS if step not in steps and paths.FILES[step.file].path().exists()]
    if kept:
        size = sum(step.megabytes for step in kept)
        print(
            f"\nalready there, left as it is: {', '.join(step.file for step in kept)} ({size} MB)"
        )
    there = " if built anew" if any(paths.FILES[s.file].path().exists() for s in steps) else ""
    size = sum(step.megabytes for step in steps)
    print(f"\nthe {len(steps)} steps above: about {size} MB{there}; nothing was built")


def _check_extra(step: Step) -> None:
    """Stop if the extra that a step needs is not installed."""
    if step.package and importlib.util.find_spec(step.package) is None:
        errors.stop(
            f"{step.file} needs {step.package}; install it with: "
            f"{errors.install_command(step.extra)}"
        )


def _build(step: Step) -> bool:
    """Run one builder and report its time, or why it failed (no network, a full disk, a service
    that is down). Tell whether it worked."""
    start = time.monotonic()
    try:
        importlib.import_module(step.module).main([])
    except (*errors.ERRORS, SystemExit) as error:
        reason = error.code if isinstance(error, SystemExit) else errors.reason_of(error)
        reason = "see above" if isinstance(reason, int) else reason  # the builder has said it
        print(f"builtalready setup: {step.file} failed: {sanitize(reason)}", file=sys.stderr)
        return False
    print(f"builtalready setup: {step.file} done ({time.monotonic() - start:.0f} s)", flush=True)
    return True


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return _folder_size(path)


def _folder_size(folder: str | Path) -> int:
    """The bytes of all files below a folder. `os.scandir` gives sizes with the names on Windows;
    the cache has tens of thousands of files."""
    try:
        with os.scandir(folder) as entries:
            return sum(_entry_size(entry) for entry in entries)
    except OSError:
        return 0


def _entry_size(entry: os.DirEntry[str]) -> int:
    """One that a search deletes meanwhile counts 0."""
    try:
        if entry.is_dir(follow_symlinks=False):
            return _folder_size(entry.path)
        return entry.stat().st_size if entry.is_file() else 0
    except OSError:
        return 0


def _file_state(file: paths.DataFile) -> dict[str, object]:
    """Path, size and age of a file; for the fresh catalog also the age of its data, which is
    older than the build. A folder of embeddings without a finished part counts as missing."""
    path = file.path()
    exists = embeddings.is_enabled() if file.name == "embeddings" else path.exists()
    exists = exists and not paths.is_off(str(path))  # the null device exists, but keeps nothing
    state: dict[str, object] = {"name": file.name, "path": str(path), "exists": exists}
    if exists:
        age = (time.time() - path.stat().st_mtime) / 86_400
        state |= {"megabytes": round(_size(path) / 2**20, 1), "age_days": round(age, 1)}
    if file.name == "fresh-catalog" and (day := catalog.snapshot_day(path)):
        data_age = (datetime.now(UTC).date() - day).days
        state |= {"data_date": day.isoformat(), "data_age_days": data_age}
    return state | {"description": file.description}


def _access() -> dict[str, str]:
    """Which CLIs are installed; for `gh` also whether it is logged in (exit code only)."""
    access = {
        name: "installed" if process_tree.find(name) else "missing"
        for name in (*routing.FAMILIES, "gh")
    }
    if gemini_cli.is_installed():
        access[routing.RESERVE] = "installed (Antigravity CLI, reserve)"
    for family in [name for name in access if name != "gh"]:
        installed = access[family].startswith("installed")
        if installed and (note := limits.limit_note(family)):
            access[family] += f", {note}"
    if access["gh"] == "installed":
        access["gh"] = _gh_login()
    return access


def _gh_login() -> str:
    """Whether the installed `gh` is logged in."""
    try:
        github_cli.gh("auth", "status", "--hostname", github_cli.HOST, timeout=20, given="")
    except ProcessError:
        return "not logged in (60 requests an hour)"
    except ProcessTimeout:
        return "unknown (no answer in 20 s)"
    except OSError:
        return "missing"
    return "logged in"


def _files_and_access() -> tuple[list[dict[str, object]], dict[str, str]]:
    """Both parts of the report at the same time: `gh` asks GitHub, which takes about a second."""
    with concurrency.pool(1) as pool:
        access = pool.submit(_access)
        return [_file_state(file) for file in paths.FILES.values()], access.result()


def status(argv: Sequence[str]) -> None:
    """Print the state of the data files and the CLI access, as text or `--json`."""
    parser = command_line.Parser(
        prog="builtalready status", description="Show data files and access."
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    files, access = _files_and_access()
    settings = [{"scope": scope, "path": str(path)} for scope, path in config.locate()]
    missing_package = embeddings.missing_package()
    notes = [missing_package] if missing_package else []
    if args.json:
        output = {"files": files, "configuration": settings, "access": access, "notes": notes}
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        _print_status(files, settings, access, notes)


def _short(path: object) -> str:
    """The path with `~` for the home folder: people paste this output into public issues."""
    text, home = str(path), str(Path.home())
    # a folder name can come from a cloned project
    return sanitize(f"~{text.removeprefix(home)}" if text.startswith(home + os.sep) else text)


def _print_file(file: dict[str, object]) -> None:
    """One line for a data file; for the fresh catalog the age is that of its data."""
    missing = "not built (optional)" if file["name"] == "embeddings" else "missing"
    detail = "switched off" if paths.is_off(str(file["path"])) else missing
    if file["exists"]:
        has_data_age = "data_age_days" in file
        age = f"data {file['data_age_days']}" if has_data_age else file.get("age_days")
        detail = f"{file['megabytes']} MB, {age} days old"
    where = "" if detail == "switched off" else _short(file["path"])
    print(f"{file['name']:<14} {detail:<26} {where}".rstrip())


def _advice() -> str:
    """The last line of `status`: is there anything to do?"""
    needed = [step.file for step in STEPS if step.file != "embeddings"]
    if any(not paths.FILES[name].path().exists() for name in needed):
        return "to do: build the missing files with `builtalready setup`"
    more = "" if embeddings.is_enabled() else "; optional: `setup --embeddings` (search by meaning)"
    return (
        "nothing to do: every file that a search needs is there; `setup` fetches newer data (once "
        f"a month is enough){more}"
    )


def _print_status(
    files: list[dict[str, object]],
    settings: list[dict[str, str]],
    access: dict[str, str],
    notes: list[str],
) -> None:
    """The text form of `status`."""
    for file in files:
        _print_file(file)
    for entry in settings or [{"scope": "none", "path": f"(see {paths.CONFIG_VARIABLE})"}]:
        print(f"{'configuration':<14} {entry['scope']:<26} {_short(entry['path'])}")
    print("access: " + ", ".join(f"{name}: {state}" for name, state in access.items()))
    for note in notes:
        print(f"note: {note}")
    if sys.platform == "win32":
        print(WINDOWS_NOTE)
    print(_advice())
