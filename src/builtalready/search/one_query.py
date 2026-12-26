"""One query without the model: your registry and the sources of `sources.toml`, searched at the
same time, merged in source order, enriched and ranked (step 1 of `pipeline`)."""

import functools
from datetime import UTC, datetime
from typing import Any, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import add_candidates
from builtalready.core.need.search_terms import term_groups
from builtalready.core.result import Result
from builtalready.core.selection.ranking import rank_all
from builtalready.core.texts import github_urls
from builtalready.core.texts.linked_tools import search_list
from builtalready.infra import concurrency, errors, progress
from builtalready.infra.disk_cache import github, once
from builtalready.infra.net import FORMAT_ERRORS, NotApplicable, Unavailable
from builtalready.search import own_registry_match
from builtalready.sources import enrich, own_registry, remote_search
from builtalready.sources.github import github_allowance, search_budget
from builtalready.sources.local import catalog, hub_index, needs
from builtalready.sources.registries import ecosystems, homebrew


class SearchOptions(NamedTuple):
    """What the caller asks of the sources, besides the need itself. A new option of this kind is
    a field here; it reaches every query of a search."""

    area: str | None = None  # also the awesome lists of this area of the registry
    starred: bool = False  # also the user's own GitHub stars


DEFAULT_OPTIONS = SearchOptions()


def select_sources(data: own_registry.Registry, area: str | None = None) -> list[dict[str, Any]]:
    """The sources to scan: the general ones and those of `--area`."""
    wanted = {"general", area}
    return [source for source in data["sources"] if wanted & set(own_registry.areas(source))]


def search_source(
    source: dict[str, Any], query: str, unavailable: dict[str, str]
) -> list[Candidate]:
    """Candidates of one source, by its `scanner` kind; query variants that failed are noted in
    `unavailable`."""
    if source["scanner"] == "github-search":
        candidates, failures = remote_search.search_github(query, catalog.strong_pairs(query))
        if failures:
            unavailable[f"{source['name']} ({len(failures)} variants)"] = "; ".join(failures)[:300]
        return candidates
    scanner = {
        "hn": remote_search.search_hn,
        "catalog": lambda text: needs.scan_catalog(text, unavailable),  # + need texts (RRF)
        "starred": remote_search.search_starred,
        "npm": lambda text: remote_search.search_packages(text, "npm"),
        "crates": lambda text: remote_search.search_packages(text, "crates"),
    }.get(source["scanner"])
    if scanner:
        return scanner(query)
    if source["scanner"] == "brew":
        candidates, note = homebrew.search_brew(term_groups(query, remote_search.dictionary()))
        if note:  # key with "/": a note, not "unavailable" in the measurement (stale cache)
            unavailable[f"{source['name']}/cache"] = note
        return candidates
    if not (name := github_urls.repo_name(source["url"])):
        raise Unavailable(f"the address of the list is not a GitHub repository: {source['url']}")
    path = f"repos/{name}/readme"
    return search_list(once(repr(("list", path)), lambda: github(path, raw=True)), query)


def _merge_sources(
    scanned: list[dict[str, Any]], query: str
) -> tuple[dict[str, Candidate], list[str], dict[str, str], dict[str, str]]:
    """Search the sources concurrently and merge the results in source order (the output equals a
    sequential run): (candidates, examined, unavailable, not_applicable). The error of one
    source, even an unexpected one, drops only that source."""
    candidates: dict[str, Candidate] = {}
    examined: list[str] = []
    unavailable: dict[str, str] = {}
    not_applicable: dict[str, str] = {}
    notes: list[dict[str, str]] = [{} for _ in scanned]
    futures = concurrency.run_concurrently(
        [
            functools.partial(search_source, source, query, source_notes)
            for source, source_notes in zip(scanned, notes, strict=True)
        ]
    )
    for source, future, added in zip(scanned, futures, notes, strict=True):
        unavailable |= added
        try:
            add_candidates(candidates, future.result(), source["name"])
            examined.append(source["name"])
        except NotApplicable as error:  # the source rejected this query: not a failure
            not_applicable[source["name"]] = str(error)[:120]
        except Unavailable as error:
            unavailable[source["name"]] = str(error)
        except FORMAT_ERRORS as error:
            unavailable[source["name"]] = f"unexpected response format ({type(error).__name__})"
        except errors.INTERNAL_ERRORS as error:
            unavailable[source["name"]] = errors.reason_of(error)
    return candidates, examined, unavailable, not_applicable


def search_one_query(data: dict[str, Any], query: str, options: SearchOptions) -> Result:
    """One query without the model: registry and sources, enriched and ranked (`pipeline.scan` adds
    the deps.dev score and the registry marks later)."""
    progress.progress(f"searching: {query[:60]}")
    selected = select_sources(data, options.area)
    extras = [{"name": "starred", "scanner": "starred"}] if options.starred else []
    scanned = [
        source for source in selected if source["scanner"] not in ("depsdev", "ecosystems")
    ] + extras
    candidates, examined, unavailable, not_applicable = _merge_sources(scanned, query)
    progress.progress(f"enriching: {len(candidates)} candidates")
    light = search_budget.is_light(query)  # a model sub-query only collects candidates
    absent: list[str] = []
    if not (light and github_allowance.is_throttled()):
        absent = enrich.enrich_all(candidates, unavailable)
    catalog.fill_from_catalog(candidates, absent)
    groups, today = term_groups(query, remote_search.dictionary()), datetime.now(UTC).date()
    enrich.read_readmes({} if light else candidates, groups, unavailable)
    neighbors = []
    if not light:
        notes = catalog.ScanNotes(examined=examined, unavailable=unavailable, absent=absent)
        neighbors = catalog.scan_neighbors(query, candidates, groups, notes)
    in_order = rank_all(candidates.values(), groups, today)
    if not light and any(source["scanner"] == "ecosystems" for source in selected):
        hub_index.count_awesome_lists(in_order)
        ecosystems.add_package_facts(in_order, unavailable)
        in_order = rank_all(in_order, groups, today)
    return {
        "query": query,
        "registry_matches": own_registry_match.find_in_registry(data, query),
        "sources_checked": examined,
        "unavailable": unavailable,
        "not_found": absent,
        "not_applicable": not_applicable,
        "neighbors": neighbors,
        "candidates": in_order,
        "model": "",
    }
