"""Verification of web candidates (network; `builtalready.llm.web_search` and
`builtalready.llm.judge` call it). An `owner/name` is read through the GitHub `repos/` endpoint (it
costs no search allowance); a 404 drops it (fabricated); archived, forked and moved repos are
flagged. A package name is checked against the ecosyste.ms registry endpoint; a missing one drops,
and if its repository is on GitHub, the repo is read too. A candidate that cannot be read
(allowance, network) drops and is counted apart: it is not counted as fabricated."""

import functools
import urllib.parse
from typing import Any

from builtalready.core import candidate_rows
from builtalready.core.output_types import Manager
from builtalready.core.safe_text import sanitize
from builtalready.core.selection.web_candidates import URL, WebCandidate
from builtalready.core.texts.github_urls import github_repo
from builtalready.infra import concurrency, errors
from builtalready.infra.net import read_json
from builtalready.sources import enrich, remote_search

ECO_RECORD = {
    "pypi": "pypi.org",
    "npm": "npmjs.org",
    "crates": "crates.io",
    "go": "proxy.golang.org",
}
MANAGERS: dict[str, Manager] = {"pypi": "pypi", "npm": "npm", "crates": "cargo", "go": "go"}
ECO = "https://packages.ecosyste.ms/api/v1/registries/{record}/packages/{name}"
VERIFICATION_MAX = 40  # candidates: at most this many are read per run (GitHub REST rate limit)


def _record_link(data: dict[str, Any]) -> str:
    """The link of a package comes only from the verified record (`registry_url`, https without
    credentials); the "seen at" address of the model never becomes the link of a candidate.
    Empty if there is none."""
    link = sanitize(data.get("registry_url") or "").strip()
    return link if URL.fullmatch(link) else ""


def _repo_from_package(suggestion: WebCandidate) -> tuple[str | None, str, str]:
    """(GitHub `owner/name` or None, state, record link): `package_missing` if the package is not
    in the registry; `not_a_repo` if it is there but its repository is not on GitHub."""
    record = ECO_RECORD.get(suggestion["record"])
    if record is None:  # "other": a name in the form `owner/name` counts as a repo
        if candidate_rows.is_repo(suggestion["name"]):
            return suggestion["name"], "repo", ""
        return None, "package_missing", ""
    address = ECO.format(record=record, name=urllib.parse.quote(suggestion["name"], safe=""))
    try:
        data = read_json(remote_search.read_https(address))
    except errors.ERRORS as error:
        return None, "package_missing" if enrich.is_not_found(error) else "unreadable", ""
    if not isinstance(data, dict):
        return None, "unreadable", ""
    if repo := github_repo(data.get("repository_url")):
        return repo, "repo", ""
    return None, "not_a_repo", _record_link(data)


def _repo(name: str) -> tuple[dict[str, Any] | None, str]:
    """(GitHub repo object or None, state): a 404 is `fabricated` (fabricated), any other error is
    `unreadable`."""
    try:
        data = read_json(remote_search.read_github(f"repos/{name}"))
    except errors.ERRORS as error:
        return None, "fabricated" if enrich.is_not_found(error) else "unreadable"
    return (data, "repo") if isinstance(data, dict) else (None, "unreadable")


def _verify_one(suggestion: WebCandidate) -> tuple[WebCandidate | None, str]:
    """One candidate: (verified candidate or None, state). The link comes only from the
    verification: for a repo the `html_url` of the `repos/` answer
    (`candidate_rows.candidate_from_repo`), for a package the page of the record; the addresses of
    the model stay in its own URL list."""
    if suggestion["record"] == "github":
        name, state, link = suggestion["name"], "repo", ""
    else:
        name, state, link = _repo_from_package(suggestion)
    if name is None:
        if state != "not_a_repo":
            return None, state
        return _package_only(suggestion, link), state
    repo, state = _repo(name)
    if repo is None:
        return None, state
    try:
        candidate = candidate_rows.candidate_from_repo(repo)
    except ValueError:
        return None, "unreadable"
    marks = (
        ("archived", repo.get("archived")),
        ("fork", repo.get("fork")),
        (f"moved: {name}", candidate["name"].lower() != name.lower()),
    )
    flag = [text for text, present in marks if present]
    candidate["sources"] = ["web"]
    return suggestion | {"name": candidate["name"], "candidate": candidate, "flag": flag}, "repo"


def _package_only(suggestion: WebCandidate, link: str) -> WebCandidate:
    """A verified package whose repository is not on GitHub: no measures, the record's link."""
    row = candidate_rows.empty_candidate(suggestion["name"], link)
    row["sources"] = ["web"]
    if system := MANAGERS.get(suggestion["record"]):
        row["ecosystem"] = system
    return suggestion | {
        "candidate": row,
        "flag": ["a package whose repository is not on GitHub"],
    }


def verify(candidates: list[WebCandidate]) -> tuple[list[WebCandidate], dict[str, int]]:
    """Verify the candidates concurrently. Returns (the verified ones, in order; drop counters:
    `fabricated` GitHub 404, `package_missing` not in the registry, `unreadable` allowance or
    network, `extra` over the ceiling, `same_name` a package of another registry with the name of an
    earlier one: a row is known by its name)."""
    selected = candidates[:VERIFICATION_MAX]
    counter = {
        "fabricated": 0,
        "package_missing": 0,
        "unreadable": 0,
        "extra": len(candidates) - len(selected),
        "same_name": 0,
    }
    result: dict[str, WebCandidate] = {}
    for future in concurrency.run_concurrently(
        [functools.partial(_verify_one, suggestion) for suggestion in selected]
    ):
        try:
            suggestion, state = future.result()
        except errors.ERRORS:
            suggestion, state = None, "unreadable"
        if suggestion is None:
            counter[state] = counter.get(state, 0) + 1
        elif suggestion["name"].lower() not in result:
            # two moved names can lead to the same repo
            result[suggestion["name"].lower()] = suggestion
        elif candidate_rows.is_another_package(
            result[suggestion["name"].lower()]["candidate"], suggestion["candidate"]
        ):
            counter["same_name"] += 1
    return list(result.values()), counter
