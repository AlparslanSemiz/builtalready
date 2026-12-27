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
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate, by_name
from builtalready.core.failures import Failures, Side
from builtalready.core.install.registries import OF_LANGUAGE
from builtalready.core.texts import package_records
from builtalready.infra import concurrency, disk_cache, errors
from builtalready.infra.net import TooLargeError, Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found

CHECKED = 20  # first GitHub candidates
PACKAGES = "https://packages.ecosyste.ms/api/v1/packages/lookup?"
# The most used packages of the repository: the facts come from the first one, the names of all are
# tried as the install name (all packages of a repository can be 80 MB).
ORDER = "&order=desc&sort="
NAMES = 3
# Go gives every major version its own record (`…/v8`), and the newest one has few dependents yet
NAMES_OF = {"go": 10}
MEASURE = "downloads"
# These registries publish no download counts: sorted by them, any subpackage may come first, with
# 0 dependents (`go.etcd.io/bbolt/internal/common` for bbolt).
MEASURE_OF = {"go": "dependent_repos_count", "maven": "dependent_repos_count"}
AWESOME = "https://awesome.ecosyste.ms/api/v1/projects/lookup?"
DAY = 24 * 3600  # seconds
KEEP = 7 * DAY
OLD = 60 * DAY
FORMAT = "3 "  # of the kept facts: a new number when `package_records` reads a record differently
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


def add_package_facts(candidates: Iterable[Candidate], unavailable: Failures) -> None:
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
    answers = concurrency.run_concurrently(reads, "enriching")  # two per candidate, in this order
    for candidate, package, lists in zip(selected, answers[::2], answers[1::2], strict=True):
        if summary := _answer(package, candidate, unavailable):
            _take_facts(candidate, summary)
            releases.from_package(candidate, summary.get("last_release"))
        candidate["usage_unread"] = package.exception() is not None
        if (count := _answer(lists, candidate, unavailable)) is not None:
            candidate["awesome"] = count


def _take_facts(candidate: Candidate, summary: dict[str, Any]) -> None:
    """Write the facts of the most used package. The search may have counted another package that
    names the repository. If the registry of this one gives no monthly count, that count stays only
    if its package is called like the repository (esbuild: Go, installed from npm), and the row says
    whose it is. The count of a small part (clap: 943) or of a stranger's package goes."""
    name = str((candidate.get("package") or ("",))[0])
    counted = (candidate.get("ecosystem"), name)
    now = (summary.get("ecosystem"), str((summary.get("package") or ("",))[0]))
    by_name(candidate).update({key: value for key, value in summary.items() if value is not None})
    if summary.get("monthly_downloads") is not None or (name and counted == now):
        return
    is_main = name.lower() == candidate["name"].rsplit("/", 1)[-1].lower()
    if is_main and not summary.get("total_downloads"):
        candidate["downloads_of"] = f"{counted[0]} {name}"
    elif name or summary.get("total_downloads"):
        candidate["monthly_downloads"] = None


def _answer(read: Future[Any], candidate: Candidate, unavailable: Failures) -> Any:
    """What one read gave; None and a note if it failed (the other read still counts)."""
    try:
        return read.result()
    except errors.ERRORS as error:
        note = errors.reason_of(error)[:120]
        place = "quota" if note == QUOTA_NOTE else candidate["name"]  # one line, not twenty
        unavailable[Side("ecosyste.ms", place)] = note
        return None


def _package_facts(candidate: Candidate) -> dict[str, Any] | None:
    """The facts of the most used package in the repository's language."""
    system = OF_LANGUAGE.get(candidate.get("language") or "")
    if not system:
        return None
    repo = urllib.parse.urlencode({"repository_url": f"https://github.com/{candidate['name']}"})

    order = ORDER + MEASURE_OF.get(system, MEASURE)
    address = f"{PACKAGES}{repo}&ecosystem={system}{order}&per_page="

    def facts(records: list[dict[str, Any]] | None) -> dict[str, Any]:
        summary = package_records.package_summary((records or [])[:1])
        if not summary:
            return {}
        names = [str(record["name"]) for record in records or [] if record.get("name")]
        if system == "go":
            dates = [record.get("latest_release_published_at") for record in records or []]
            summary["last_release"] = releases.later(*dates)
        return summary | {"ecosystem": system, "top_packages": names[:NAMES]}

    try:
        return _remembered(f"{address}{NAMES_OF.get(system, NAMES)}", list, facts)
    except TooLargeError:  # hundreds of versions each (Prisma)
        return _remembered(f"{address}1", list, facts)


def facts_of(system: str, name: str) -> dict[str, Any]:
    """The facts of one package by its name; empty if the service does not know it."""
    query = urllib.parse.urlencode({"ecosystem": system, "name": name})

    def facts(records: list[dict[str, Any]] | None) -> dict[str, Any]:
        return package_records.package_summary((records or [])[:1])

    return _remembered(PACKAGES + query, list, facts) or {}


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
    file = directory and directory / hashlib.sha256((FORMAT + address).encode()).hexdigest()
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
