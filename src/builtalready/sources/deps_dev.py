"""deps.dev (network): the OpenSSF Scorecard of a repository and the record of a package version
(known vulnerabilities, signed origin). Every address is read once per run."""

import functools
import re
import urllib.parse
from collections.abc import Iterable
from typing import Any

from builtalready.core import github_urls, parsing
from builtalready.infra import concurrency, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found

SCORECARD_MAX = 5  # first candidates
PREVIEW = re.compile(r"-|dev|\d(?:a|b|rc)\d", re.I)  # 2.0.0.dev6, 1.0rc1, 5.0.0-beta.2


def scorecard(repo: str) -> str:
    """The OpenSSF Scorecard score in the deps.dev project record; "none" if there is no record."""
    try:
        project = urllib.parse.quote(f"github.com/{repo}", safe="")
        record = read_json(remote_search.read_https(f"https://api.deps.dev/v3/projects/{project}"))
    except Unavailable as error:
        if is_not_found(error):
            return "none"
        raise
    score = (record.get("scorecard") or {}).get("overallScore")
    return "none" if score is None else str(score)


def latest(system: str, name: str) -> dict[str, Any]:
    """The deps.dev record of the version an installer takes: the default one, or the newest
    stable one if the default is a preview. Empty if there is no such package."""
    if system == "packagist":
        return _packagist(name)
    versions = _package(system, name).get("versions") or []
    default = next((entry for entry in versions if entry.get("isDefault")), None)
    if default is None:
        return {}
    if PREVIEW.search(default["versionKey"]["version"]):
        stable = [entry for entry in versions if not PREVIEW.search(entry["versionKey"]["version"])]
        default = max(stable, key=lambda entry: entry.get("publishedAt") or "", default=default)
    return _package(system, name, default["versionKey"]["version"])


def _packagist(name: str) -> dict[str, Any]:
    """The newest version of a PHP package in the same form (deps.dev does not know Packagist)."""
    try:
        data = read_json(remote_search.read_https(f"https://repo.packagist.org/p2/{name}.json"))
    except Unavailable as error:
        if is_not_found(error):
            return {}
        raise
    newest = next(iter((data.get("packages") or {}).get(name) or []), {})
    repo = github_urls.github_repo((newest.get("source") or {}).get("url"))
    projects = [{"projectKey": {"id": f"github.com/{repo}"}}] if repo else []
    return {"publishedAt": newest.get("time"), "relatedProjects": projects}


def _package(system: str, name: str, version: str | None = None) -> dict[str, Any]:
    """The record of a package or of one version; empty if deps.dev does not know it (404)."""
    url = f"https://api.deps.dev/v3/systems/{system}/packages/{urllib.parse.quote(name, safe='')}"
    if version is not None:
        url += f"/versions/{urllib.parse.quote(version, safe='')}"
    try:
        return read_json(remote_search.read_https(url))
    except Unavailable as error:
        if is_not_found(error):
            return {}
        raise


def score_all(
    candidates: Iterable[parsing.Candidate], examined: list[str], unavailable: dict[str, str]
) -> None:
    """The Scorecard score of the first GitHub candidates in order (concurrent). An error is a
    note per candidate ("deps.dev/owner/name"). If at least one answer arrives, deps.dev counts
    as examined; if none does, the source is unavailable."""
    repos = [candidate for candidate in candidates if isinstance(candidate["stars"], int)][
        :SCORECARD_MAX
    ]
    if not repos:
        return  # nothing to look at: deps.dev does not count as examined
    answers = concurrency.run_concurrently(
        [functools.partial(scorecard, candidate["name"]) for candidate in repos]
    )
    failures = {}
    for candidate, score in zip(repos, answers, strict=True):
        try:
            candidate["scorecard"] = score.result()
        except errors.ERRORS as error:
            failures[f"deps.dev/{candidate['name']}"] = errors.reason_of(error)
    if len(failures) == len(repos):
        unavailable["deps.dev"] = next(iter(failures.values()))
    else:
        examined.append("deps.dev")
        unavailable |= failures
