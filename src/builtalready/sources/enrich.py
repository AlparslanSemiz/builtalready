"""Candidate enrichment of the search (network; `builtalready.search.pipeline` calls it): measures
from the GitHub repo endpoint, moved repos, the README intro and ecosyste.ms (package: latest
release, downloads, dependents; awesome: in how many list sections). Reads go through the single
reads of one run (`remote_search.read_github`, `read_https`) and the concurrent pool. An error
becomes a note per candidate; no value is invented. The pure mapping lives in
`builtalready.core`."""

import functools
import time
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
ENRICH_MAX, README_MAX, ECOSYSTEM_MAX = 15, 10, 20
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
# The anonymous hourly quota can be used up by others; then nothing is asked until it is renewed.
QUOTA: dict[str, float] = {"end": 0.0}
QUOTA_NOTE = "hourly quota for anonymous users reached; usage and release dates can be missing"
QUOTA_WAIT = 600  # seconds, if the server does not name the time


def enrich_all(candidates: dict[str, parsing.Candidate], unavailable: dict[str, str]) -> list[str]:
    """Fill the measures of GitHub repos that came from a list, HN or a package from the repo
    endpoint. A repo that GitHub does not find (HTTP status 404, not an error text) leaves the
    candidates whatever its source and is returned (`owner/name`, lower case; the note
    `repos/owner/name` stays)."""
    absent = []
    missing = [
        (key, candidate)
        for key, candidate in candidates.items()
        if candidate["stars"] == "?" and parsing.is_repo(candidate["name"])
    ]
    missing = missing[:ENRICH_MAX]
    github_batch.prefetch(
        [candidate["name"] for _, candidate in missing]
    )  # one GraphQL request if on (uses no core allowance)
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}")
        for _, candidate in missing
    ]
    for (candidate_key, candidate), answer in zip(
        missing, concurrency.run_concurrently(reads), strict=True
    ):
        try:
            fresh = parsing.candidate_from_repo(read_json(answer.result()))
            candidate.update(
                {
                    key: value
                    for key, value in fresh.items()
                    if key not in ("sources", "scorecard", "text")
                }
            )
            candidate["description"] = (
                fresh["description"]
                if fresh["description"] != "?"
                else candidate.get("description", "?")
            )
            candidate["text"] = f"{fresh['text']} {candidate.get('text') or ''}"
        except errors.ERRORS as error:
            unavailable[f"repos/{candidate['name']}"] = errors.reason_of(error)
            if is_not_found(error):
                absent.append(candidate["name"].lower())
                del candidates[candidate_key]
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
    names = [candidate["name"] for candidate in [*result["candidates"][:REFRESHED], *web]] + list(
        extra_names
    )
    names = [name for name in names if parsing.is_repo(name)]
    github_batch.prefetch(names)
    requested, rows = {name.lower() for name in names}, {}
    for candidate in result["candidates"]:
        if candidate["name"].lower() in requested and (live := _live(candidate["name"])):
            candidate.update({key: live[key] for key in FRESH_FIELDS if live[key] != "?"})
            candidate.pop("catalog_stale", None)
        first = rows.setdefault(candidate["name"].lower(), candidate)
        if first is not candidate:
            first["sources"] = list(dict.fromkeys([*first["sources"], *candidate["sources"]]))
    result["candidates"] = list(rows.values())
    for entry in web:
        entry["name"] = live["name"] if (live := _live(entry["name"])) else entry["name"]
    for carrier, field in ((result.get("name_guesses"), "found"), (result, "hub_neighbors"),
                          (result, "channel_pool")):  # fmt: skip
        if carrier and carrier.get(field):
            carrier[field] = [(_live(name) or {"name": name})["name"] for name in carrier[field]]


def current_name(name: str) -> str:
    """Today's `owner/name` of a repo (GitHub redirects an old name); the same name if unread."""
    try:
        return str(read_json(remote_search.read_github(f"repos/{name}"))["full_name"])
    except errors.ERRORS:
        return name


def is_not_found(error: BaseException) -> bool:
    """Is the error an HTTP 404 answer of the server (the status counts, not the message text)?"""
    return isinstance(error, Unavailable) and error.http.state == 404


def moved_repos(candidates: Sequence[parsing.Candidate]) -> list[tuple[parsing.Candidate, str]]:
    """(candidate, new `owner/name`) for candidates from the stale catalog whose repo moved (GitHub
    redirects the old name to the new repo). An unreadable candidate is skipped. Used only to match
    the registry."""
    candidates = [candidate for candidate in candidates if parsing.is_repo(candidate["name"])]
    github_batch.prefetch([candidate["name"] for candidate in candidates])
    answers = concurrency.run_concurrently(
        [
            functools.partial(remote_search.read_github, f"repos/{candidate['name']}")
            for candidate in candidates
        ]
    )
    moved = []
    for candidate, answer in zip(candidates, answers, strict=True):
        try:
            new_name = str(read_json(answer.result())["full_name"])
        except errors.ERRORS:
            continue
        if new_name.lower() != candidate["name"].lower() and parsing.is_repo(new_name):
            moved.append((candidate, new_name))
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
        candidate
        for candidate in candidates.values()
        if candidate.get("readme")
        and parsing.is_repo(candidate["name"])
        and ranking.relevance(candidate, groups) < 1
    ]
    missing.sort(
        key=lambda candidate: -candidate["stars"] if isinstance(candidate["stars"], int) else 0
    )
    missing = missing[:README_MAX]
    github_batch.prefetch_readmes(
        [candidate["name"] for candidate in missing]
    )  # batched by GraphQL if on (uses no core allowance)
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}/readme", raw=True)
        for candidate in missing
    ]
    for candidate, answer in zip(missing, concurrency.run_concurrently(reads), strict=True):
        try:
            candidate["readme_intro"] = parsing.readme_intro(answer.result())
        except errors.ERRORS as error:
            unavailable[f"repos/{candidate['name']}/readme"] = errors.reason_of(error)[:120]


def _ecosystems(address: str, kind: type = dict) -> Any:  # the JSON body
    """An ecosyste.ms read; 404 (no record) gives None, any other error raises `Unavailable`. A
    used-up quota (429) is remembered until its end."""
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


def ecosystem(candidates: Iterable[parsing.Candidate], unavailable: dict[str, str]) -> None:
    """ecosyste.ms data for the first `ECOSYSTEM_MAX` GitHub candidates: latest release, downloads
    and dependents of the most downloaded package of their language, and the number of awesome list
    sections (not asked if `awesome` came from the local index: `slots.local_list_counts`). An
    error becomes a note per candidate; the data of the other candidates is kept."""
    selected = [candidate for candidate in candidates if isinstance(candidate["stars"], int)][
        :ECOSYSTEM_MAX
    ]
    jobs: list[Callable[[], Any]] = []
    for candidate in selected:
        repo_query = urllib.parse.urlencode(
            {"repository_url": f"https://github.com/{candidate['name']}"}
        )
        system = ECOSYSTEM.get(candidate.get("language") or "")
        package = f"{ECO}{repo_query}&ecosystem={system}&{ECO_ORDER}"
        jobs += [
            functools.partial(_ecosystems, package, list) if system else lambda: None,
            functools.partial(
                _ecosystems, AWESOME + urllib.parse.urlencode({"url": candidate["url"]})
            )
            if "awesome" not in candidate
            else lambda: None,
        ]
    answers = concurrency.run_concurrently(jobs)
    for candidate, package_answer, awesome_answer in zip(
        selected, answers[::2], answers[1::2], strict=True
    ):
        try:
            if system := ECOSYSTEM.get(candidate.get("language") or ""):
                summary = parsing.package_summary(package_answer.result() or [])
                candidate.update(summary | ({"ecosystem": system} if summary else {}))
                counts = ("monthly_downloads", "dependents", "total_downloads")
                candidate["usage"] = parsing.usage_text(*map(candidate.get, counts))
            if (project := awesome_answer.result()) is not None:
                candidate["awesome"] = len(set(project.get("categories") or []))
        except errors.ERRORS as error:
            note = errors.reason_of(error)[:120]
            place = "quota" if note == QUOTA_NOTE else candidate["name"]  # one line, not twenty
            unavailable[f"ecosyste.ms/{place}"] = note
