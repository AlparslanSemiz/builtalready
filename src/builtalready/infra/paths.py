"""Where builtalready keeps its files: everything lives under one cache root (`$BUILTALREADY_HOME`,
else `$XDG_CACHE_HOME/builtalready`, else `~/.cache/builtalready`). Each file can be moved on its
own with the environment variable in `FILES`."""

import os
from dataclasses import dataclass
from pathlib import Path


def is_off(value: str) -> bool:
    """Does the value of a variable switch its file off? `/dev/null` does on every system, and so
    does the system's own name of the null device (`NUL` on Windows, in any case)."""
    return value == "/dev/null" or os.path.normcase(value) == os.path.normcase(os.devnull)


def named(value: str) -> Path:
    """The path that a variable names. `/dev/null` becomes the null device of this system: on
    Windows it would be a folder `dev` on the current drive, and a write would create it."""
    return Path(os.devnull) if is_off(value) else Path(value)


@dataclass(frozen=True)
class DataFile:
    """One data file or directory: short name, environment variable, name under the cache root."""

    name: str
    variable: str
    file: str
    description: str

    def path(self) -> Path:
        """The path from the environment variable, else the default under the cache root."""
        value = os.environ.get(self.variable)
        return named(value) if value else cache_root() / self.file


FILES = {
    data_file.name: data_file
    for data_file in (
        DataFile("catalog", "BUILTALREADY_CATALOG", "catalog.db",
                 "GitHub repositories with 50+ stars (OSSInsight dump, ODC-BY)"),
        DataFile("repositories", "BUILTALREADY_REPOSITORIES", "repositories.tsv.gz",
                 "source of both catalogs: GitHub repositories (OSSInsight dump, ODC-BY)"),
        DataFile("fresh-catalog", "BUILTALREADY_FRESH_CATALOG", "fresh-catalog.db",
                 "newer and smaller repositories (ClickHouse public data)"),
        DataFile("hubs", "BUILTALREADY_HUB_INDEX", "hubs.db",
                 "index of awesome lists and other hubs"),
        DataFile("needs", "BUILTALREADY_NEEDS", "needs.db",
                 "descriptions by other people (awesome lists, tldr, Debian)"),
        DataFile("embeddings", "BUILTALREADY_EMBEDDINGS", "embeddings-en",
                 "semantic index: search by meaning (optional)"),
        DataFile("exam-history", "BUILTALREADY_EXAM_HISTORY", "exam-history.jsonl",
                 "results of earlier exams"),
        DataFile("history", "BUILTALREADY_HISTORY", "history.jsonl",
                 "your searches and choices (stays on this machine)"),
        DataFile("cache", "BUILTALREADY_CACHE", "cache",
                 "answers of GitHub, models, the web and Homebrew"),
    )
}  # fmt: skip


def cache_root() -> Path:
    """The directory that holds every file of builtalready."""
    if home := os.environ.get("BUILTALREADY_HOME"):
        return Path(home)
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "builtalready"


def cache_dir() -> Path:
    """The disk cache."""
    return FILES["cache"].path()


CONFIG_VARIABLE = "BUILTALREADY_CONFIG"  # one file instead of the two below; /dev/null: none
PROJECT_CONFIG = "builtalready.toml"  # in the working directory or above, up to the repository


def user_config() -> Path:
    """The user's defaults: `$XDG_CONFIG_HOME/builtalready/config.toml`, else under
    `~/.config`."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "builtalready" / "config.toml"


def project_config(start: Path) -> Path | None:
    """The project's defaults: inside a git repository the first `PROJECT_CONFIG` from `start`
    up to the repository root (a directory with `.git`); outside any repository only `start`
    itself counts, so no file in `/tmp` or `/` speaks for every directory below it. A link or a
    directory with that name is returned too: the reader refuses it."""
    for directory in _project_directories(start):
        if os.path.lexists(directory / PROJECT_CONFIG):
            return directory / PROJECT_CONFIG
    return None


def _project_directories(start: Path) -> list[Path]:
    """Where a project file may lie: `start` up to the repository root, else `start` alone."""
    chain = [start, *start.parents]
    for depth, directory in enumerate(chain):
        if (directory / ".git").exists():
            return chain[: depth + 1]
    return [start]
