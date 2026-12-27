"""deps.dev (network): the OpenSSF Scorecard of a repository and the record of a package version
(known vulnerabilities, signed origin). Every address is read once per run."""

import functools
import re
import urllib.parse
from collections.abc import Iterable, Iterator
from typing import Any

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Side
from builtalready.infra import concurrency, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.enrich import is_not_found
from builtalready.sources.registries import registry_records

SCORECARD_MAX = 5  # first candidates
PREVIEW = re.compile(  # 2.0.0.dev6, 1.0rc1, 1.0b2, 2.0-b1, 7.0.0-M3, 1.0-SNAPSHOT
    r"(?<![a-z])(?:alpha|beta|rc|cr|pr|pre|preview|dev|snapshot|milestone|[abm](?=\d)|ea|eap|canary"
    r"|nightly)(?![a-z])",
    re.I,
)


EMPTY = "0.0.0"  # the version of a reserved name without content (`inkstitch` on PyPI)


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


def is_preview(system: str, version: str) -> bool:
    """Is it a preview by its words, or by a hyphen before the build metadata, as in semantic
    versions? Maven's hyphen says nothing: `33.8.0-jre` is a release of guava."""
    hyphen = system != "maven" and "-" in version.split("+", 1)[0]
    return hyphen or PREVIEW.search(version) is not None


SPONSORS = "github.com/sponsors/"  # a link that says nothing about the source


def latest(system: str, name: str) -> dict[str, Any]:
    """The deps.dev record of the version an installer takes: the default one, or the newest
    stable one if the default is a preview (not for npm, which installs its tag `latest` whatever it
    names: react-data-grid 7.0.0-beta). Empty if there is no such package. Packagist, Hex and
    pub.dev, which deps.dev does not know, give their own record in the same form.
    `firstPublishedAt` is the date of the oldest version (deps.dev only)."""
    if system in registry_records.READERS:
        return registry_records.READERS[system](name)
    versions = _package(system, name).get("versions") or []
    default = next((entry for entry in versions if entry.get("isDefault")), None)
    if default is None:
        return {}
    if system != "npm" and is_preview(system, default["versionKey"]["version"]):
        stable = [
            entry for entry in versions if not is_preview(system, entry["versionKey"]["version"])
        ]
        default = max(stable, key=lambda entry: entry.get("publishedAt") or "", default=default)
    if default["versionKey"]["version"] == EMPTY:
        return {}
    record = _package(system, name, default["versionKey"]["version"])
    first = min(
        (entry["publishedAt"] for entry in versions if entry.get("publishedAt")), default=""
    )
    if (
        system == "pypi"
        and record
        and all(SPONSORS in str(one.get("url")) for one in record.get("links") or [])
        and all(SPONSORS in str(one) for one in record.get("relatedProjects") or [])
    ):
        record |= _of_pypi(name)
    return record | ({"firstPublishedAt": first} if record and first else {})


def _of_pypi(name: str) -> dict[str, Any]:
    """The links and the date that deps.dev lacks for some packages (microsandbox, homr) and PyPI
    has. Nothing if PyPI gives no answer: the package then stays unproven, as before."""
    try:
        page = read_json(
            remote_search.read_https(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
        )
    except Unavailable:
        return {}
    info, files = page.get("info") or {}, page.get("urls") or []
    addresses = [*(info.get("project_urls") or {}).values(), info.get("home_page")]
    found: dict[str, Any] = {
        "links": [{"label": "HOMEPAGE", "url": address} for address in addresses if address]
    }
    published = files[0].get("upload_time_iso_8601") if files else None
    return found | ({"publishedAt": published} if published else {})


def earlier(system: str, name: str) -> Iterator[dict[str, Any]]:
    """The records of up to three older versions, read one by one: from the middle, the first
    quarter and the start of the package's history. None for the registries deps.dev does not
    know."""
    if system in registry_records.READERS:
        return
    dated = [
        entry for entry in _package(system, name).get("versions") or [] if "publishedAt" in entry
    ]
    dated.sort(key=lambda entry: entry["publishedAt"])
    for place in sorted({len(dated) // 2, len(dated) // 4, 0} if dated else (), reverse=True):
        yield _package(system, name, dated[place]["versionKey"]["version"])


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


RESOLVED = ("npm", "pypi", "cargo", "maven")  # registries whose dependencies deps.dev resolves


def direct_dependencies(system: str, name: str) -> list[str] | None:
    """The packages that the version an installer takes asks for itself; None if deps.dev resolves
    none for this registry."""
    if system not in RESOLVED or not (record := latest(system, name)):
        return None
    version = urllib.parse.quote(record["versionKey"]["version"], safe="")
    package = urllib.parse.quote(name, safe="")
    url = f"https://api.deps.dev/v3/systems/{system}/packages/{package}/versions/{version}"
    try:
        graph = read_json(remote_search.read_https(f"{url}:dependencies"))
    except errors.ERRORS:
        if system != "npm":
            raise
        graph = {}  # axios on the day of its release
    if graph.get("error") or not graph.get("nodes"):
        return _stated_by_npm(name) if system == "npm" else None
    return [
        str((node.get("versionKey") or {}).get("name", ""))
        for node in graph["nodes"]
        if node.get("relation") == "DIRECT"
    ]


def _stated_by_npm(name: str) -> list[str]:
    """The dependencies in the newest manifest on npm."""
    address = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/latest"
    return list(read_json(remote_search.read_https(address)).get("dependencies") or {})


def advisory_title(advisory: str) -> str:
    """The title of a security advisory."""
    url = f"https://api.deps.dev/v3/advisories/{urllib.parse.quote(advisory, safe='')}"
    return str(read_json(remote_search.read_https(url)).get("title") or "")


def first_repos(candidates: Iterable[Candidate]) -> list[Candidate]:
    """The first `SCORECARD_MAX` GitHub candidates (known stars): those that get a Scorecard."""
    return [candidate for candidate in candidates if isinstance(candidate["stars"], int)][
        :SCORECARD_MAX
    ]


def score_all(candidates: Iterable[Candidate], examined: list[str], unavailable: Failures) -> None:
    """The Scorecard score of the first GitHub candidates in order (concurrent). An error is a
    note per candidate ("deps.dev/owner/name"). If at least one answer arrives, deps.dev counts
    as examined; if none does, the source is unavailable."""
    repos = first_repos(candidates)
    if not repos:
        return  # nothing to look at: deps.dev does not count as examined
    answers = concurrency.run_concurrently(
        [functools.partial(scorecard, candidate["name"]) for candidate in repos], "scoring"
    )
    failures: Failures = {}
    for candidate, score in zip(repos, answers, strict=True):
        try:
            candidate["scorecard"] = score.result()
        except errors.ERRORS as error:
            failures[Side("deps.dev", candidate["name"])] = errors.reason_of(error)
    if len(failures) == len(repos):
        unavailable["deps.dev"] = next(iter(failures.values()))
    else:
        examined.append("deps.dev")
        unavailable |= failures
