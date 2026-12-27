"""Package manager source family (network and local cache): the Homebrew formula and cask index is
downloaded once a day and kept as plain records in the user cache, outside the repository (up to
30 days; `disk_cache.read` and `write` read it and write it atomically). The search is local
(`core.install.brew_search`). Without a network and with a cache of 30 days or less, the cache is
read and marked "stale"; with neither, `Unavailable`. Reads go through `builtalready.infra.net`
(https only, body size limit on); the cache file counts as untrusted data too (`read_json`)."""

import functools
import json
import threading
import time
from collections.abc import Callable

from builtalready.core.candidate import Candidate
from builtalready.core.install import brew_search
from builtalready.core.install.brew_search import BrewRecord
from builtalready.core.install.ownership import Package
from builtalready.core.texts import github_urls
from builtalready.infra import disk_cache
from builtalready.infra.net import FORMAT_ERRORS, Unavailable, fetch, read_json
from builtalready.infra.paths import cache_dir

DAY = 86_400
REFRESH, LIFETIME = DAY, 30 * DAY  # renewed daily; a cache older than 30 days is not used
INDEX_MAX = 64 * 1024 * 1024  # formula.json is about 33 MB, cask.json about 20 MB
BREW_API = f"{brew_search.BREW}/api"
BREW_FILES = {
    "formula": "formula.json",
    "cask": "cask.json",
    "formula_installs": "analytics/install/30d.json",
    "cask_installs": "analytics/cask-install/30d.json",
}


def download_brew() -> list[BrewRecord]:
    """Download the Homebrew index and the 30-day install analytics as records."""
    data = {
        name: read_json(
            fetch(f"{BREW_API}/{path}", size_max=INDEX_MAX), kind=dict if "_" in name else list
        )
        for name, path in BREW_FILES.items()
    }
    installs = {"formula": data["formula_installs"], "cask": data["cask_installs"]}
    try:
        return brew_search.brew_records(
            data["formula"], data["cask"], installs, github_urls.github_repo
        )
    except FORMAT_ERRORS as error:
        raise Unavailable(f"malformed Homebrew index ({type(error).__name__})") from error


def _is_list(text: str) -> bool:
    """A list of records of this format (lists as long as a `BrewRecord`)? Anything else is a broken
    cache entry."""
    try:
        records = read_json(text, kind=list)
    except Unavailable:
        return False
    return isinstance(records, list) and all(
        isinstance(record, list) and len(record) == len(BrewRecord._fields) for record in records
    )


def cached(name: str, download: Callable[[], list]) -> tuple[list, str | None]:
    """Records and note of the cache entry `name` (the note is None if it is fresh). If the entry
    is older than a day, missing or broken (it is deleted), `download()` is tried; on a network
    error an entry of at most `LIFETIME` comes back with a "stale" note. If the cache cannot be
    written, the downloaded records still come back with a note (`disk_cache.write`)."""
    path = cache_dir() / f"{name}.json"
    record = disk_cache.read(path, LIFETIME, _is_list)
    if record is not None and record[1] < REFRESH:
        return read_json(record[0], kind=list), None
    try:
        records = download()
    except Unavailable:
        if record is None:
            raise
        stale = f"stale: {int(record[1] // DAY)} days (could not be refreshed)"
        return read_json(record[0], kind=list), stale
    return records, disk_cache.write(path, json.dumps(records, ensure_ascii=False)) or None


# the index file of this record format: `brew.json` holds the five-field records that earlier
# versions read, so going back to one of them still works; it is neither read nor removed here
INDEX = "brew-5"  # 3: without disabled entries; 4: with license and home; 5: deprecated
BREW_LOCK = threading.Lock()  # concurrent scans read the index once


FAILED_WAIT = 300  # seconds: a failed download is not tried again at once by every caller
FAILED: dict[str, tuple[float, Unavailable]] = {}


@functools.cache
def _brew_index() -> tuple[list[BrewRecord], str | None]:
    records, note = cached(INDEX, download_brew)
    return [BrewRecord(*record) for record in records], note


def brew_index() -> tuple[list[BrewRecord], str | None]:
    """The Homebrew records, read once per process, and the staleness note. A failure is
    remembered for `FAILED_WAIT` seconds: the callers wait for each other."""
    with BREW_LOCK:
        end, error = FAILED.get(INDEX, (0.0, Unavailable("")))
        if time.monotonic() < end:
            raise Unavailable(str(error))
        try:
            return _brew_index()
        except Unavailable as error:
            FAILED[INDEX] = (time.monotonic() + FAILED_WAIT, error)
            raise


def repo_licenses() -> dict[str, str]:
    """Repository (lower case) → the license that its most installed formula states."""
    try:
        records, _ = brew_index()
    except Unavailable:
        return {}
    records = sorted(records, key=lambda record: record.installs)
    return {
        record.repo.lower(): record.license for record in records if record.repo and record.license
    }


def package_of(record: BrewRecord) -> Package:
    """How to install a formula or cask."""
    return {
        "manager": "brew" if record.kind == "formula" else "brew --cask",
        "name": record.token,
        "confirmed_by": "homebrew",
    }


def repo_formulas() -> dict[str, BrewRecord]:
    """Repository (lower case) → its formula or cask: of each kind the one that has the
    repository's name (`loki`, not its client `logcli`), else the most installed one; of these
    two the more installed one (the other may be for Linux only). Empty if the index
    cannot be read."""
    try:
        records, _ = brew_index()
    except Unavailable:
        return {}
    rows = [(record.repo.lower(), record) for record in records if record.repo]
    rows.sort(key=lambda row: (row[1].token.lower() == row[0].split("/")[1], row[1].installs))
    best_of_kind = {(repo, record.kind): (repo, record) for repo, record in rows}  # the last one
    return dict(sorted(best_of_kind.values(), key=lambda row: row[1].installs))


@functools.cache
def side_products() -> frozenset[str]:
    """Repositories (lower case) with several formulas or casks of which none has the name of the
    project: `dartaotruntime` is not the Dart SDK, one Nerd Font is not all of them."""
    try:
        records, _ = brew_index()
    except Unavailable:
        return frozenset()
    names: dict[str, set[str]] = {}
    for record in records:
        if record.repo:
            names.setdefault(record.repo.lower(), set()).add(record.token.split("@")[0].lower())
    return frozenset(
        repo for repo, tokens in names.items() if len(tokens) > 1 and not tokens & _own_names(repo)
    )


def _own_names(repo: str) -> set[str]:
    owner, name = repo.split("/")
    return {owner, name, f"{owner}-{name}", f"{name}-{owner}"}


def search_brew(groups: list[set[str]]) -> tuple[list[Candidate], str | None]:
    """Local search in Homebrew: (candidates, cache note: stale or not writable)."""
    records, stale = brew_index()
    found = brew_search.search_local(records, groups)
    return [
        brew_search.brew_candidate(record, rank) for rank, (_, record) in enumerate(found, 1)
    ], stale
