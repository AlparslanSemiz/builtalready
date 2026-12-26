"""ecosyste.ms (network): packages of a repository (latest release, downloads, dependents) and the
number of awesome list sections that name it.

The service has one hourly quota for all anonymous users. So the few facts that are used are kept
on disk (`KEEP`), an old record (`OLD`) is better than none while the quota is used up, and
nothing more is asked until it is renewed."""

import functools
import hashlib
import json
import time
import urllib.parse
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate
from builtalready.core.output_types import Manager
from builtalready.core.texts import package_records
from builtalready.infra import concurrency, disk_cache, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found

SYSTEMS: dict[
    str, Manager
] = {  # main language of a repository: package ecosystem (name at ecosyste.ms and deps.dev)
    "Python": "pypi",
    "JavaScript": "npm",
    "TypeScript": "npm",
    "Rust": "cargo",
    "Go": "go",
    "Ruby": "rubygems",
    "PHP": "packagist",
    "C#": "nuget",
    "F#": "nuget",
    "Java": "maven",
    "Kotlin": "maven",
    "Scala": "maven",
    "Elixir": "hex",
    "Erlang": "hex",
    "Dart": "pub",
}
CHECKED = 20  # first GitHub candidates
PACKAGES = "https://packages.ecosyste.ms/api/v1/packages/lookup?"
ORDER = "per_page=1&sort=downloads&order=desc"  # the most downloaded one (all can be 80 MB)
AWESOME = "https://awesome.ecosyste.ms/api/v1/projects/lookup?"
DAY = 24 * 3600  # seconds
KEEP = 7 * DAY
OLD = 60 * DAY
DISK_MAX = 10 * 1024 * 1024  # bytes
STORE: dict[str, Path | None] = {"dir": None}  # `enable` sets it when a command starts
QUOTA: dict[str, float] = {"end": 0.0}  # epoch s; set when the service says the quota is used up
QUOTA_NOTE = "hourly quota for anonymous users reached; usage and release dates can be missing"
QUOTA_WAIT = 600  # seconds, if the server does not name the time


def enable(directory: Path) -> None:
    """Keep the facts on disk (the command calls this); very old records are deleted."""
    disk_cache.ensure_dir(directory)
    disk_cache.prune(directory, OLD, DISK_MAX)
    STORE["dir"] = directory


def add_package_facts(candidates: Iterable[Candidate], unavailable: dict[str, str]) -> None:
    """Facts for the first `CHECKED` GitHub candidates: latest release, downloads and dependents of
    the most downloaded package of their language, and the number of awesome list sections (not
    asked if `awesome` came from the local index: `hub_index.count_awesome_lists`). An error
    becomes a note per candidate; the facts of the other candidates are kept."""
    selected = [candidate for candidate in candidates if isinstance(candidate["stars"], int)]
    selected = selected[:CHECKED]
    reads: list[Callable[[], Any]] = [
        functools.partial(read, candidate)
        for candidate in selected
        for read in (_package_facts, _awesome_count)
    ]
    answers = concurrency.run_concurrently(reads)  # two per candidate, in this order
    for candidate, package, lists in zip(selected, answers[::2], answers[1::2], strict=True):
        try:
            if summary := package.result():
                candidate.update(summary)
                releases.from_package(candidate, summary.get("last_release"))
                counts = ("monthly_downloads", "dependents", "total_downloads")
                candidate["usage"] = package_records.usage_text(*map(candidate.get, counts))
            if (count := lists.result()) is not None:
                candidate["awesome"] = count
        except errors.ERRORS as error:
            note = errors.reason_of(error)[:120]
            place = "quota" if note == QUOTA_NOTE else candidate["name"]  # one line, not twenty
            unavailable[f"ecosyste.ms/{place}"] = note


def _package_facts(candidate: Candidate) -> dict[str, Any] | None:
    """The facts of the most downloaded package in the repository's language."""
    system = SYSTEMS.get(candidate.get("language") or "")
    if not system:
        return None
    repo = urllib.parse.urlencode({"repository_url": f"https://github.com/{candidate['name']}"})

    def facts(records: list[dict[str, Any]] | None) -> dict[str, Any]:
        summary = package_records.package_summary(records or [])
        return summary | ({"ecosystem": system} if summary else {})

    return _remembered(f"{PACKAGES}{repo}&ecosystem={system}&{ORDER}", list, facts)


def _awesome_count(candidate: Candidate) -> int | None:
    """The number of awesome list sections that name the repository; None if already known."""
    if "awesome" in candidate:
        return None

    def count(project: dict[str, Any] | None) -> int | None:
        return None if project is None else len(set(project.get("categories") or []))

    return _remembered(AWESOME + urllib.parse.urlencode({"url": candidate["url"]}), dict, count)


def _remembered(address: str, kind: type, facts: Callable[[Any], Any]) -> Any:  # JSON values
    """`facts` of the answer (None for a 404), from disk if fresh enough; an old record stands in
    for an answer that cannot be read."""
    directory = STORE["dir"]
    file = directory and directory / hashlib.sha256(address.encode()).hexdigest()
    if file and (record := disk_cache.read(file, KEEP)):
        return json.loads(record[0])
    try:
        value = facts(_read(address, kind))
    except Unavailable:
        if file and (record := disk_cache.read(file, OLD)):
            return json.loads(record[0])
        raise
    if file:
        disk_cache.write(file, json.dumps(value))
    return value


def _read(address: str, kind: type) -> Any:  # the JSON body
    """The answer, or None for a 404 (no record). A used-up quota (429) is remembered until its
    end."""
    if time.time() < QUOTA["end"]:
        raise Unavailable(QUOTA_NOTE)
    try:
        return read_json(remote_search.read_https(address), kind=kind)
    except Unavailable as error:
        if is_not_found(error):
            return None
        if error.http.state == 429:
            reset = error.http.headers.get("x-ratelimit-reset", "")
            QUOTA["end"] = float(reset) if reset.isdigit() else time.time() + QUOTA_WAIT
            raise Unavailable(QUOTA_NOTE) from error
        raise
