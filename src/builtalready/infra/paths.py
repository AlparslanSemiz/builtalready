"""Where builtalready keeps its files: everything lives under one cache root (`$BUILTALREADY_HOME`,
else `$XDG_CACHE_HOME/builtalready`, else `~/.cache/builtalready`). Each file can be moved on its
own with the environment variable in `FILES`."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DataFile:
    """One data file or directory: short name, environment variable, name under the cache root."""

    name: str
    variable: str
    file: str
    description: str

    def path(self) -> Path:
        """The path from the environment variable, else the default under the cache root."""
        return Path(os.environ.get(self.variable) or cache_root() / self.file)


FILES = {
    data_file.name: data_file
    for data_file in (
        DataFile("catalog", "BUILTALREADY_CATALOG", "catalog.db",
                 "GitHub repositories with 50+ stars (OSSInsight dump, ODC-BY)"),
        DataFile("small-repositories", "BUILTALREADY_SMALL_REPOSITORIES",
                 "small-repositories.tsv.gz",
                 "repositories with 10-49 stars that are alive; part of the fresh catalog"),
        DataFile("fresh-catalog", "BUILTALREADY_FRESH_CATALOG", "fresh-catalog.db",
                 "newer and smaller repositories (ClickHouse public data)"),
        DataFile("hubs", "BUILTALREADY_HUB_INDEX", "hubs.db",
                 "index of awesome lists and other hubs"),
        DataFile("needs", "BUILTALREADY_NEEDS", "needs.db",
                 "descriptions by other people (awesome lists, tldr, Debian)"),
        DataFile("embeddings", "BUILTALREADY_EMBEDDINGS", "embeddings-en",
                 "embedding index of deep mode (optional)"),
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
