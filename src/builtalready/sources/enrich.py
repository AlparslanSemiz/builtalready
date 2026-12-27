"""Candidate enrichment of the search (network; `builtalready.search.pipeline` calls it): measures
from the GitHub repo endpoint, moved repos and the README intro (packages: `ecosystems`). Reads go
through the single reads of one run (`remote_search.read_github`) and the concurrent pool. An
error becomes a note per candidate; no value is invented. The pure mapping lives in
`builtalready.core`."""

import functools
from collections.abc import Sequence

from builtalready.core import candidate_rows, releases
from builtalready.core.candidate import Candidate, by_name
from builtalready.core.failures import Failures, Side
from builtalready.core.output_types import WebCandidate
from builtalready.core.result import Result, drop_not_found, not_found
from builtalready.core.selection import ranking
from builtalready.core.texts import readme_text
from builtalready.infra import concurrency, disk_cache, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import remote_search
from builtalready.sources.github import github_allowance, github_batch

REFRESHED = 40  # first candidates: live name and measures (one GraphQL request)
# Facts of a live row that never replace the known ones: GitHub has none of them (`sources`,
# `scorecard`), they are merged (`releases`), or the ranking has already used them. Every other
# field of `candidate_rows.candidate_from_repo` is renewed, a new one too.
MERGED = ("sources", "scorecard", "text", "last_release", "github_release")
NOT_RENEWED = (*MERGED, "topics", "language")
ENRICH_MAX = 15  # candidates whose missing measures are read
README_MAX = 10  # READMEs read


def enrich_all(candidates: dict[str, Candidate], unavailable: Failures) -> list[str]:
    """Fill the measures of GitHub repos that came from a list, HN or a package from the repo
    endpoint. A repo that GitHub does not find (HTTP status 404, not an error text) leaves the
    candidates whatever its source and is returned (`owner/name`, lower case; the note
    `repos/owner/name` stays)."""
    absent = []
    missing = [
        (key, candidate)
        for key, candidate in candidates.items()
        if candidate["stars"] == "?" and candidate_rows.is_repo(candidate["name"])
    ]
    missing = missing[:ENRICH_MAX]
    # one batched request if on (uses no core allowance)
    github_batch.prefetch([candidate["name"] for _, candidate in missing])
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}")
        for _, candidate in missing
    ]
    answers = concurrency.run_concurrently(reads, "enriching")
    for (candidate_key, candidate), answer in zip(missing, answers, strict=True):
        try:
            _take(candidate, candidate_rows.candidate_from_repo(read_json(answer.result())))
        except errors.ERRORS as error:
            unavailable[Side("repos", candidate["name"])] = errors.reason_of(error)
            if is_not_found(error):
                absent.append(candidate["name"].lower())
                del candidates[candidate_key]
    return absent


def _take(candidate: Candidate, fresh: Candidate) -> None:
    """The repo's measures over the row (its description too, unless GitHub has none: then the
    known one stays); its text only adds, its release date only raises the known one."""
    kept = (*MERGED, "description")
    known = _described(candidate.get("description"))
    github = _described(fresh.get("description"))
    by_name(candidate).update({key: value for key, value in fresh.items() if key not in kept})
    candidate["description"] = github if github != "?" else known
    releases.from_github(candidate, fresh.get("github_release"))
    candidate["text"] = f"{fresh.get('text', '')} {candidate.get('text') or ''}"


def _described(value: object) -> str:
    """A description, or "?" for none, an empty one or one of blanks only."""
    return value if isinstance(value, str) and value.strip() else "?"


def _live(name: str) -> Candidate | None:
    """The live row of a repo from the run cache (no network); None if it is not there."""
    if (text := disk_cache.peek(github_batch.key(f"repos/{name}", None, False))) is None:
        return None
    try:
        return candidate_rows.candidate_from_repo(read_json(text))
    except errors.ERRORS:
        return None


PACKAGE_FACTS = (*candidate_rows.USE, "package_license")


def was_read(name: str) -> bool:
    """Is the live row of a repo in the run cache (read by `refresh` or from disk)?"""
    return _live(name) is not None


def refresh(result: Result, extra_names: Sequence[str] = (), first: int = REFRESHED) -> None:
    """Today's name and measures of the first `first` candidates, the web candidates and
    `extra_names` (the judge pool), from one batched GraphQL read (if it is on; no fallback to
    single REST calls); GitHub's latest release can only raise the release date. A moved repo
    merges with its earlier row (one repo takes one place, the later release date stays), and a
    stale catalog measure and archived flag are renewed. A repo in `not_found` or one that GitHub
    clearly has not (`github_batch.prefetch`, which joins `not_found`) leaves the result and its
    lists. An unreadable candidate stays as it is."""
    drop_not_found(result)
    web = (result.get("web") or {}).get("candidates", [])
    head = [*result["candidates"][:first], *web]
    names = [candidate["name"] for candidate in head] + list(extra_names)
    names = [name for name in names if candidate_rows.is_repo(name)]
    if new := github_batch.prefetch(names):
        result["not_found"] = sorted({*result.get("not_found", []), *new})
    gone = set(not_found(result))
    requested = {name.lower() for name in names}
    result["candidates"] = _renewed_rows(result["candidates"], requested, gone)
    _renew_lists(result, web, gone)


def _renewed_rows(
    candidates: list[Candidate], requested: set[str], gone: set[str]
) -> list[Candidate]:
    """The candidates that still exist, with today's measures if `requested`; rows that now have
    the same name merge into the first one."""
    rows: dict[str, Candidate] = {}
    renamed: set[int] = set()  # ids of rows whose package facts were read for the old name
    for candidate in candidates:
        if candidate["name"].lower() in gone:
            continue
        if candidate["name"].lower() in requested and (live := _live(candidate["name"])):
            if live["name"].lower() != candidate["name"].lower():
                renamed.add(id(candidate))
                candidate.pop("usage_unread", None)  # `last_order.count_use` counts again
            today = {key: value for key, value in live.items() if key not in NOT_RENEWED}
            by_name(candidate).update({key: value for key, value in today.items() if value != "?"})
            if str(candidate.get("language") or "?") == "?":  # a row from crates.io has none
                candidate["language"] = live.get("language", "?")
            releases.from_github(candidate, live.get("github_release"))
            candidate.pop("catalog_stale", None)
        kept = rows.setdefault(candidate["name"].lower(), candidate)
        if kept is not candidate:
            if id(kept) in renamed and id(candidate) not in renamed and "package" in candidate:
                _take_package_facts(kept, candidate)
            releases.merge(kept, candidate)
            candidate_rows.merge_rows(kept, candidate)
    return list(rows.values())


def _take_package_facts(kept: Candidate, other: Candidate) -> None:
    """Replace the facts of a package, all together: a count without its owner says nothing."""
    row = by_name(kept)
    for field in PACKAGE_FACTS:
        row.pop(field, None)
    row.update({field: value for field, value in other.items() if field in PACKAGE_FACTS})


def _renew_lists(result: Result, web: list[WebCandidate], gone: set[str]) -> None:
    """Today's names in the web candidates and the name lists; names in `gone` leave them."""
    web[:] = [entry for entry in web if str(entry["name"]).lower() not in gone]
    for entry in web:
        if live := _live(entry["name"]):
            entry["name"] = live["name"]
    name_lists = (
        (result.get("name_guesses"), "found"),
        (result, "hub_neighbors"),
        (result, "channel_pool"),
        (result, "channel_others"),
    )
    for carrier, field in name_lists:
        if carrier and carrier.get(field):
            kept = [name for name in carrier[field] if str(name).lower() not in gone]
            carrier[field] = [(_live(name) or {"name": name})["name"] for name in kept]


def current_name(name: str) -> str:
    """Today's `owner/name` of a repo (GitHub redirects an old name); the same name if GitHub has
    no such repo. Raises if it cannot be read."""
    try:
        return str(read_json(remote_search.read_github(f"repos/{name}"))["full_name"])
    except Unavailable as error:
        if is_not_found(error):
            return name
        raise


def is_not_found(error: BaseException) -> bool:
    """Is the error an HTTP 404 answer of the server (the status counts, not the message text)?"""
    return isinstance(error, Unavailable) and error.http.state == 404


def moved_repos(
    candidates: Sequence[Candidate],
) -> list[tuple[Candidate, str]]:
    """(candidate, new `owner/name`) for candidates from the stale catalog whose repo moved (GitHub
    redirects the old name to the new repo). An unreadable candidate is skipped. Used only to match
    the registry."""
    candidates = [
        candidate for candidate in candidates if candidate_rows.is_repo(candidate["name"])
    ]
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
        if new_name.lower() != candidate["name"].lower() and candidate_rows.is_repo(new_name):
            moved.append((candidate, new_name))
    return moved


def read_readmes(
    candidates: dict[str, Candidate],
    groups: Sequence[set[str]],
    unavailable: Failures,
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
        and candidate_rows.is_repo(candidate["name"])
        and ranking.relevance(candidate, groups) < 1
    ]
    missing.sort(key=_stars_descending)
    missing = missing[:README_MAX]
    # batched if on (uses no core allowance)
    github_batch.prefetch_readmes([candidate["name"] for candidate in missing])
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}/readme", raw=True)
        for candidate in missing
    ]
    answers = concurrency.run_concurrently(reads, "enriching")
    for candidate, answer in zip(missing, answers, strict=True):
        try:
            candidate["readme_intro"] = readme_text.readme_intro(answer.result())
        except errors.ERRORS as error:
            unavailable[Side("repos", f"{candidate['name']}/readme")] = errors.reason_of(error)[
                :120
            ]


def _stars_descending(candidate: Candidate) -> int:
    """Sort key: most starred first, unknown stars as none."""
    stars = candidate["stars"]
    return -stars if isinstance(stars, int) else 0
