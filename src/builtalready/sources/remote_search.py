"""Reads from outside sources for the search (network; `builtalready.search.pipeline` calls it):
GitHub search (with query variants), Hacker News, npm, crates.io and, optionally, your own GitHub
stars. Enrichment of candidates is in `enrich.py` and uses the same single reads (`read_github`,
`read_https`). Every call goes through `builtalready.infra.net` (https only, no keys, `gh` with a
list of arguments); an error is `Unavailable` and no value is invented. Independent requests run
concurrently (`run_concurrently`; the number at a time and the search quota are set in `infra.net`)
and the results are handled in order, so the output equals a sequential run. The same request goes
out once per run (`disk_cache.once`). The pure mapping lives in `builtalready.core`."""

import functools
import re
import urllib.parse
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from typing import Any, NamedTuple

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.need import language_filter, search_terms
from builtalready.core.selection import ranking
from builtalready.core.texts import github_urls, linked_tools, package_records
from builtalready.infra import disk_cache, errors, json_schema, net, net_opener
from builtalready.infra.concurrency import run_concurrently
from builtalready.infra.disk_cache import github
from builtalready.infra.errors import ERRORS, reason_of
from builtalready.infra.files import read_toml
from builtalready.infra.github_quota import USED_UP
from builtalready.infra.net import NotApplicable, Unavailable, fetch, read_json, read_list
from builtalready.sources.github import github_batch, search_budget

DICTIONARY = "dictionary.toml"
# results per request
GITHUB_MAX = 10
HN_MAX = 10
PACKAGE_MAX = 10
PACKAGE_TEXT = 64  # npm search text is limited to 64 characters (400 ERR_TEXT_LENGTH)
STARS_PAGES = 30  # pages of 100 of your own stars
STARS_MAX = 5  # matching ones that become candidates


PART_OF_REPO = re.compile(r"(repos/[\w.-]+/[\w.-]+)/")


def _public(text: str) -> str:
    """The answer, unless it describes a private repository that the user's login can see: for this
    tool it does not exist (404), so neither its name nor its texts reach a result or a model."""
    try:
        record = read_json(text, object)
    except Unavailable:
        return text  # not JSON: no repository record; the reader judges it
    if isinstance(record, dict) and record.get("private") is True:
        raise Unavailable("a private repository is left out", None, net.Http(404))
    return text


def read_github(path: str, param: dict[str, str | int] | None = None, raw: bool = False) -> str:
    """A GitHub read; the same request goes out once per run (`disk_cache.once`). Repo measures and
    READMEs come from the persistent cache if it is on (`github_batch.persistent`). A private
    repository gives a 404, and none of its files is asked for."""
    key = github_batch.key(path, param, raw)
    if raw:

        def read() -> str:
            _refuse_private(path)
            return github(path, param, raw=True)

        return disk_cache.once(key, lambda: github_batch.persistent(path, True, read))
    if param is None:
        text = disk_cache.once(
            key, lambda: github_batch.persistent(path, False, lambda: _public(github(path)))
        )
        return _public(text)  # also one that an earlier version stored
    return disk_cache.once(key, lambda: github(path, param))


def _refuse_private(path: str) -> None:
    """Before a file of a repository is read: is the repository public now? GitHub itself is asked,
    once per run: a record on disk can be a week old, and the owner may have closed the repository
    since. Without `gh` GitHub is asked without a login, and shows nothing private."""
    if not net.is_installed() or not (part := PART_OF_REPO.match(path)):
        return
    repo = part[1]
    try:
        disk_cache.once(repr(("public now", repo)), lambda: _public(github(repo)))
    except Unavailable as error:
        if error.http.state == 404:
            github_batch.forget(repo.removeprefix("repos/"))
        raise


def read_source_list(name: str) -> str:
    """The README of a list that a registry names as a source. The user chose it, so it is read as
    it is; only the repositories it links to become candidates."""
    path = f"repos/{name}/readme"
    return disk_cache.once(repr(("source list", name)), lambda: github(path, None, raw=True))


def read_https(address: str) -> str:
    """An HTTPS read; the same address is read once per run."""
    return disk_cache.once(repr(("https", address)), lambda: fetch(address))


def read_page(address: str) -> str:
    """A page whose address comes from a repository: read once per run, and only from the public
    internet (`net_opener.public_only`)."""

    def read() -> str:
        with net_opener.public_only():
            return fetch(address)

    return disk_cache.once(repr(("https", address)), read)


@functools.cache
def dictionary() -> search_terms.Dictionary:
    """The query expansion dictionary (`DICTIONARY`; inside the package, checked by its schema)."""
    data = read_toml(DICTIONARY)
    if problems := json_schema.validator("dictionary")(data):
        errors.stop(f"{DICTIONARY} does not match its schema: {problems}")
    return data


def search_github(
    query: str, strong: Sequence[tuple[str, str]] = ()
) -> tuple[list[Candidate], list[str]]:
    """GitHub repo search with variants (`search_terms.variants`); the rank of a candidate in each
    variant adds to its `rrf`. Returns (candidates, variants that failed or came back incomplete);
    `Unavailable` if none can be searched, `NotApplicable` if GitHub refused every one. A variant
    that hit the search allowance is retried once (`_retry_with_quota`); if it fails again it is
    skipped ("· allowance") and counts as missing."""
    variants = search_budget.plan_searches(
        query, dictionary(), search_terms.variants(query, dictionary(), strong=strong)
    )
    searches = [_variant_search(variant_query, sort) for variant_query, sort in variants]
    answers = _retry_with_quota(searches, run_concurrently(searches))
    candidates: dict[str, Candidate] = {}
    failures: list[str] = []
    for (variant_query, _), answer in zip(variants, answers, strict=True):
        _take_answer(variant_query, answer, candidates, failures)
    # the run's quota waits used up: one note for all variants, first (the joined text is cut)
    failures = sorted(dict.fromkeys(failures), key=lambda failure: USED_UP not in failure)
    if failures and not candidates:
        raise Unavailable("; ".join(failures)[:300])
    refused = [answer.exception() for answer in answers]
    if refused and all(isinstance(error, NotApplicable) for error in refused):
        raise NotApplicable("GitHub accepted no form of this query")
    return list(candidates.values()), failures


def _variant_search(variant_query: str, sort: str | None) -> Callable[[], str]:
    """The request of one variant, not yet sent."""
    param: dict[str, str | int] = {"q": variant_query, "per_page": GITHUB_MAX}
    if sort:
        param["sort"] = sort
    return functools.partial(read_github, "search/repositories", param)


def _take_answer(
    variant_query: str,
    answer: Future[str],
    candidates: dict[str, Candidate],
    failures: list[str],
) -> None:
    """Record the search in the budget, add its repos, or note why the variant is missing."""
    try:
        if quota_exhausted(answer.exception()):
            search_budget.write("skipped", f"{variant_query} · allowance")
        text = answer.result()
        page, found = read_json(text), read_list(text, "items")
        search_budget.write("used", variant_query)
        _add_page(variant_query, found, candidates, failures)
        if page.get("incomplete_results") is True:  # GitHub could not finish the search
            failures.append(
                f"{variant_query}: GitHub reported an incomplete result (incomplete_results)"
            )
    except NotApplicable:
        return  # GitHub did not accept this variant (422): not applicable, not missing
    except ERRORS as error:
        reason = reason_of(error)
        failures.append(reason if USED_UP in reason else f"{variant_query}: {reason}")


def _add_page(
    variant_query: str,
    items: list[Any],
    candidates: dict[str, Candidate],
    failures: list[str],
) -> None:
    """Add the repos of one search page to `candidates` and note malformed ones in `failures`."""
    good, broken = candidate_rows.repo_list(items)
    if broken:  # the good items stay; the page is incomplete
        failures.append(f"{variant_query}: {broken} malformed items")
    for rank, repo in good:
        candidate = candidates.setdefault(repo["name"].lower(), {**repo, "rrf": 0.0})
        candidate["rrf"] = candidate.get("rrf", 0.0) + ranking.rrf(rank)
        candidate["readme"] = candidate.get("readme") or search_terms.README in variant_query


def quota_exhausted(error: BaseException | None) -> bool:
    """Has the GitHub search allowance run out (403 or 429 with "rate limit" in the message)?"""
    if not isinstance(error, Unavailable) or error.http.state not in (403, 429):
        return False
    return "rate limit" in f"{error} {error.http.message}".lower()


def _retry_with_quota[T](
    jobs: Sequence[Callable[[], T]], first: list[Future[T]]
) -> list[Future[T]]:
    """Jobs that failed because the allowance ran out run once more, in order (`infra.net` waits for
    the allowance to reopen, at most `github_quota.QUOTA_CAP`); other results stay as they are."""
    result = list(first)
    for i, future in enumerate(first):
        if quota_exhausted(future.exception()):
            result[i] = run_concurrently([jobs[i]])[0]
    return result


def search_neighbors(query: str, topic: str) -> list[Candidate]:
    """Second round for a neighbor topic (`topic:<topic>`, by stars, with the language filter)."""
    _, language = search_terms.parse_terms(query, dictionary())
    github_query = f"topic:{topic}" + language_filter.github_qualifier(language)
    text = read_github(
        "search/repositories", {"q": github_query, "per_page": GITHUB_MAX, "sort": "stars"}
    )
    good, _ = candidate_rows.repo_list(read_list(text, "items"))
    return [{**candidate, "rrf": ranking.rrf(rank)} for rank, candidate in good]


def search_hn(query: str) -> list[Candidate]:
    """Hacker News (Algolia): stories with a query term in the title that link to a GitHub repo."""
    terms, _ = search_terms.parse_terms(query, dictionary())
    address = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
        {"query": " ".join(terms) or query, "tags": "story", "hitsPerPage": HN_MAX}
    )
    groups, candidates = search_terms.term_groups(query, dictionary()), []
    for hit in read_list(read_https(address), "hits"):
        if ranking.hn_fits(hit.get("title") or "", hit.get("url"), groups):
            candidate = linked_tools.candidate_from_link(hit["title"], hit["url"])
            candidate["hn"] = f"{hit.get('points', '?')} points"
            candidates.append(candidate)
    return candidates


class PackageSearch(NamedTuple):
    """How one package registry is searched."""

    address: str  # with `{text}` (search words, quoted) and `{most}` (rows)
    field: str  # the list in the answer
    languages: frozenset[str]  # languages of its packages; a need for another one does not ask it
    row: Callable[[dict[str, Any], package_records.RepoResolver], Candidate]


PACKAGE_SEARCHES = {  # by `scanner` in `data/sources.toml`
    "npm": PackageSearch(
        "https://registry.npmjs.org/-/v1/search?text={text}&size={most}",
        "objects",
        frozenset({"javascript", "typescript"}),
        package_records.npm_candidate,
    ),
    "crates": PackageSearch(
        "https://crates.io/api/v1/crates?q={text}&per_page={most}",
        "crates",
        frozenset({"rust"}),
        package_records.crate_candidate,
    ),
}


def _package_rows(found: list[Any], registry: PackageSearch) -> list[Candidate]:
    """The rows of the items; a malformed item drops only itself, unless all of them are."""
    rows, broken = [], None
    for package in found:
        try:
            rows.append(registry.row(package, github_urls.github_repo))
        except (KeyError, ValueError, AttributeError, TypeError) as error:
            broken = error
    if broken and not rows:
        raise broken
    return rows


def search_packages(query: str, scanner: str) -> list[Candidate]:
    """Search one package registry (`PACKAGE_SEARCHES`); empty if the need names a language that it
    does not serve."""
    registry = PACKAGE_SEARCHES[scanner]
    terms, language = search_terms.parse_terms(query, dictionary())
    if language is not None and language not in registry.languages:
        return []
    text = urllib.parse.quote(search_terms.fit_within(terms or [query], PACKAGE_TEXT))
    address = registry.address.format(text=text, most=PACKAGE_MAX)
    found = read_list(read_https(address), registry.field)
    candidates = _package_rows(found, registry)
    return [{**candidate, "rrf": ranking.rrf(rank)} for rank, candidate in enumerate(candidates, 1)]


@functools.cache
def stars_of() -> tuple[Candidate, ...]:
    """Your GitHub stars (with the `gh` identity; paged, at most `STARS_PAGES` * 100)."""
    everything = []
    for page in range(1, STARS_PAGES + 1):
        chunk = read_json(github("user/starred", {"per_page": 100, "page": page}), kind=list)
        everything += [candidate for _, candidate in candidate_rows.repo_list(chunk)[0]]
        if len(chunk) < 100:
            break
    return tuple(everything)


def search_starred(query: str) -> list[Candidate]:
    """Starred repos where at least two thirds of the terms occur in name, description or topics."""
    groups = search_terms.term_groups(query, dictionary())
    matching = [
        candidate for candidate in stars_of() if ranking.relevance(candidate, groups) >= 2 / 3
    ]
    matching.sort(key=lambda candidate: -ranking.relevance(candidate, groups))
    return [{**candidate, "sources": []} for candidate in matching[:STARS_MAX]]
