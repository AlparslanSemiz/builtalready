"""Candidate enrichment of the search (network; `builtalready.search.pipeline` calls it): measures
from the GitHub repo endpoint, moved repos, the README intro, ecosyste.ms (package: latest release,
downloads, dependents; awesome: in how many list sections) and the deps.dev Scorecard. Reads go
through the single reads of one run (`remote_search.read_github`, `read_https`) and the
concurrent pool. An error becomes a note per candidate; no value is invented. The pure mapping
lives in `builtalready.core`."""

import functools
import urllib.parse
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from builtalready.core import parsing, ranking
from builtalready.infra import concurrency, disk_cache, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import github_allowance, github_batch, remote_search

REFRESHED = 40  # first candidates: live name and measures (one GraphQL request)
FRESH_FIELDS = ("name", "url", "stars", "last_push", "license", "open_issues", "owner", "archived",
                "description", "created", "homepage")  # fmt: skip
ENRICH_MAX, SCORECARD_MAX, README_MAX, ECOSYSTEM_MAX = 15, 5, 10, 20
ECOSYSTEM = {
    "Python": "pypi",
    "JavaScript": "npm",
    "TypeScript": "npm",
    "Rust": "cargo",
    "Go": "go",
}
ECO = "https://packages.ecosyste.ms/api/v1/packages/lookup?"
ECO_ORDER = (
    "per_page=1&sort=downloads&order=desc"  # only the most downloaded (the full list can be 80 MB)
)
AWESOME = "https://awesome.ecosyste.ms/api/v1/projects/lookup?"


def enrich_all(candidates: dict[str, parsing.Candidate], unavailable: dict[str, str]) -> list[str]:
    """Fill the measures of GitHub repos that came from a list, HN or a package from the repo
    endpoint. A repo that GitHub does not find (HTTP status 404, not an error text) leaves the
    candidates whatever its source and is returned (`owner/name`, lower case; the note
    `repos/owner/name` stays)."""
    absent = []
    missing = [
        (k, a) for k, a in candidates.items() if a["stars"] == "?" and parsing.is_repo(a["name"])
    ]
    missing = missing[:ENRICH_MAX]
    github_batch.prefetch(
        [a["name"] for _, a in missing]
    )  # one GraphQL request if on (uses no core allowance)
    read = [functools.partial(remote_search.read_github, f"repos/{a['name']}") for _, a in missing]
    for (key, a), answer in zip(missing, concurrency.run_concurrently(read), strict=True):
        try:
            full = parsing.candidate_from_repo(read_json(answer.result()))
            a.update({k: v for k, v in full.items() if k not in ("sources", "scorecard", "text")})
            a["description"] = (
                full["description"] if full["description"] != "?" else a.get("description", "?")
            )
            a["text"] = f"{full['text']} {a.get('text') or ''}"
        except errors.ERRORS as error:
            unavailable[f"repos/{a['name']}"] = errors.reason_of(error)
            if is_not_found(error):
                absent.append(a["name"].lower())
                del candidates[key]
    return absent


def _live(name: str) -> parsing.Candidate | None:
    """The live row of a repo from the run cache (no network); None if it is not there."""
    if (text := disk_cache.peek(github_batch.key(f"repos/{name}", None, False))) is None:
        return None
    try:
        return parsing.candidate_from_repo(read_json(text))
    except errors.ERRORS:
        return None


def refresh(result: dict[str, Any], extra_names: Sequence[str] = ()) -> None:
    """Today's name and measures of the first `REFRESHED` candidates, the web candidates and
    `extra_names` (the judge pool), from one batched GraphQL read (if it is on; no fallback to
    single REST calls). A moved repo merges with its earlier row (one repo takes one place), and a
    stale catalog measure and archived flag are renewed. An unreadable candidate stays as it is."""
    web = (result.get("web") or {}).get("candidates", [])
    names = [a["name"] for a in [*result["candidates"][:REFRESHED], *web]] + list(extra_names)
    names = [name for name in names if parsing.is_repo(name)]
    github_batch.prefetch(names)
    requested, rows = {name.lower() for name in names}, {}
    for a in result["candidates"]:
        if a["name"].lower() in requested and (live := _live(a["name"])):
            a.update({k: live[k] for k in FRESH_FIELDS if live[k] != "?"})
            a.pop("catalog_stale", None)
        first = rows.setdefault(a["name"].lower(), a)
        if first is not a:
            first["sources"] = list(dict.fromkeys([*first["sources"], *a["sources"]]))
    result["candidates"] = list(rows.values())
    for w in web:
        w["name"] = live["name"] if (live := _live(w["name"])) else w["name"]
    for carrier, field in ((result.get("name_guesses"), "found"), (result, "hub_neighbors"),
                          (result, "channel_pool")):  # fmt: skip
        if carrier and carrier.get(field):
            carrier[field] = [(_live(name) or {"name": name})["name"] for name in carrier[field]]


def is_not_found(error: BaseException) -> bool:
    """Is the error an HTTP 404 answer of the server (the status counts, not the message text)?"""
    return isinstance(error, Unavailable) and error.http.state == 404


def moved_repos(candidates: Sequence[parsing.Candidate]) -> list[tuple[parsing.Candidate, str]]:
    """(candidate, new `owner/name`) for candidates from the stale catalog whose repo moved (GitHub
    redirects the old name to the new repo). An unreadable candidate is skipped. Used only to match
    the registry."""
    candidates = [a for a in candidates if parsing.is_repo(a["name"])]
    github_batch.prefetch([a["name"] for a in candidates])
    answers = concurrency.run_concurrently(
        [functools.partial(remote_search.read_github, f"repos/{a['name']}") for a in candidates]
    )
    moved = []
    for a, answer in zip(candidates, answers, strict=True):
        try:
            new = str(read_json(answer.result())["full_name"])
        except errors.ERRORS:
            continue
        if new.lower() != a["name"].lower() and parsing.is_repo(new):
            moved.append((a, new))
    return moved


def read_readmes(
    candidates: dict[str, parsing.Candidate],
    groups: Sequence[set[str]],
    unavailable: dict[str, str],
) -> None:
    """Write the README intro to `readme_intro` for candidates that match in the README but lack
    some term in name, description and topics (the most starred `README_MAX`). The text is
    untrusted: it only feeds the relevance score, never the output. Nothing is read while the core
    allowance is low (`github_allowance.is_throttled`)."""
    if github_allowance.is_throttled():
        return
    missing = [
        a
        for a in candidates.values()
        if a.get("readme") and parsing.is_repo(a["name"]) and ranking.relevance(a, groups) < 1
    ]
    missing.sort(key=lambda a: -a["stars"] if isinstance(a["stars"], int) else 0)
    missing = missing[:README_MAX]
    github_batch.prefetch_readmes(
        [a["name"] for a in missing]
    )  # batched by GraphQL if on (uses no core allowance)
    read = [
        functools.partial(remote_search.read_github, f"repos/{a['name']}/readme", raw=True)
        for a in missing
    ]
    for a, answer in zip(missing, concurrency.run_concurrently(read), strict=True):
        try:
            a["readme_intro"] = parsing.readme_intro(answer.result())
        except errors.ERRORS as error:
            unavailable[f"repos/{a['name']}/readme"] = errors.reason_of(error)[:120]


def _ecosystems(address: str, kind: type = dict) -> Any:  # the JSON body
    """An ecosyste.ms read; 404 (no record) gives None, any other error raises `Unavailable`."""
    try:
        return read_json(remote_search.read_https(address), kind=kind)
    except Unavailable as error:
        if is_not_found(error):
            return None
        raise


def ecosystem(candidates: Iterable[parsing.Candidate], unavailable: dict[str, str]) -> None:
    """ecosyste.ms data for the first `ECOSYSTEM_MAX` GitHub candidates: latest release, downloads
    and dependents of the most downloaded package of their language, and the number of awesome list
    sections (not asked if `awesome` came from the local index: `slots.local_list_counts`). An
    error becomes a note per candidate; the data of the other candidates is kept."""
    selected = [a for a in candidates if isinstance(a["stars"], int)][:ECOSYSTEM_MAX]
    jobs: list[Callable[[], Any]] = []
    for a in selected:
        repo = urllib.parse.urlencode({"repository_url": f"https://github.com/{a['name']}"})
        eco = ECOSYSTEM.get(a.get("language") or "")
        package = f"{ECO}{repo}&ecosystem={eco}&{ECO_ORDER}"
        jobs += [
            functools.partial(_ecosystems, package, list) if eco else lambda: None,
            functools.partial(_ecosystems, AWESOME + urllib.parse.urlencode({"url": a["url"]}))
            if "awesome" not in a
            else lambda: None,
        ]
    answers = concurrency.run_concurrently(jobs)
    for a, package_answer, awesome in zip(selected, answers[::2], answers[1::2], strict=True):
        try:
            if eco := ECOSYSTEM.get(a.get("language") or ""):
                summary = parsing.package_summary(package_answer.result() or [])
                a.update(summary | ({"ecosystem": eco} if summary else {}))
            if (project := awesome.result()) is not None:
                a["awesome"] = len(set(project.get("categories") or []))
        except errors.ERRORS as error:
            unavailable[f"ecosyste.ms/{a['name']}"] = errors.reason_of(error)[:120]


def scorecard(repo: str) -> str:
    """The OpenSSF Scorecard score in the deps.dev project record; "none" if there is no record."""
    try:
        project = urllib.parse.quote(f"github.com/{repo}", safe="")
        data = read_json(remote_search.read_https(f"https://api.deps.dev/v3/projects/{project}"))
    except Unavailable as error:
        if is_not_found(error):
            return "none"
        raise
    score = (data.get("scorecard") or {}).get("overallScore")
    return "none" if score is None else str(score)


def advisories(candidate: parsing.Candidate) -> list[str]:
    """Ids of the known vulnerabilities in the latest release of the candidate's package
    (deps.dev, from OSV); empty without a package or a record."""
    package = candidate.get("package") or ()
    if not (package and all(package)):
        return []
    name, version = (urllib.parse.quote(str(part), safe="") for part in package)
    system = candidate.get("ecosystem")
    url = f"https://api.deps.dev/v3/systems/{system}/packages/{name}/versions/{version}"
    try:
        return [a["id"] for a in read_json(remote_search.read_https(url)).get("advisoryKeys", [])]
    except Unavailable as error:
        if is_not_found(error):
            return []
        raise


def score_all(
    candidates: Iterable[parsing.Candidate], examined: list[str], unavailable: dict[str, str]
) -> None:
    """deps.dev data for the first GitHub candidates in order (concurrent): Scorecard score and
    known vulnerabilities. An error is a note per candidate ("deps.dev/owner/name"). If at least
    one answer arrives, deps.dev counts as examined; if none does, the source is unavailable."""
    repos = [a for a in candidates if isinstance(a["stars"], int)][:SCORECARD_MAX]
    if not repos:
        return  # nothing to look at: deps.dev does not count as examined
    jobs: list[Callable[[], Any]] = [functools.partial(scorecard, a["name"]) for a in repos]
    jobs += [functools.partial(advisories, a) for a in repos]
    answers = concurrency.run_concurrently(jobs)
    failures = {}
    for a, score, known in zip(repos, answers, answers[len(repos) :], strict=False):
        try:
            a["scorecard"] = score.result()
            a["advisories"] = known.result()
        except errors.ERRORS as error:
            failures[f"deps.dev/{a['name']}"] = errors.reason_of(error)
    if len(failures) == len(repos):
        unavailable["deps.dev"] = next(iter(failures.values()))
    else:
        examined.append("deps.dev")
        unavailable |= failures
