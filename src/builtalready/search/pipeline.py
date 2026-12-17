"""The search pipeline behind `builtalready "<need>"` (the command line is `cli.find`).

`scan` asks the keyless sources of `sources.toml` (`select_sources`, `scan_source`), enriches
and ranks the candidates and, unless the model is off, expands the query with a model (a query
of more than one word; `llm.expansion`). `--deep` adds the spec, web search by two model
families and the judge (`llm.judge`). The ranking is not stars alone. Nothing is written to the
repository and no shell runs; a source that fails becomes "unavailable" and no value is made
up. The model gives the verdict."""

import functools
from datetime import UTC, datetime
from typing import Any

from builtalready.core import github_urls, judging, query_conditions, render
from builtalready.core.parsing import REPO_NAME, Candidate, add_candidates, search_list
from builtalready.core.ranking import demote_dead, rank_all, term_groups
from builtalready.infra import concurrency, errors, progress
from builtalready.infra.disk_cache import github, once, run_scope
from builtalready.infra.net import FORMAT_ERRORS, NotApplicable, Unavailable
from builtalready.llm import expansion, judge, need_spec, web_search
from builtalready.search import registry_match, slots
from builtalready.sources import (
    catalog,
    enrich,
    github_allowance,
    github_batch,
    homebrew,
    needs,
    registry,
    remote_search,
    search_budget,
)

__all__ = ["REPO_NAME", "Unavailable"]  # tests and callers import them from here
NON_ENGLISH_WARNING = (
    "a non-English query is weak without a model, ask in English (the model is off or unavailable)"
)
# output of `scan`: query, registry_matches, sources_checked, candidates, ... (goes to JSON)
Result = dict[str, Any]


def select_sources(data: registry.Registry, area: str | None = None) -> list[dict[str, Any]]:
    """The sources to scan: the general ones and those of `--area`."""
    return [k for k in data["sources"] if {"general", area} & set(registry.areas(k))]


def scan_source(k: dict[str, Any], query: str, unavailable: dict[str, str]) -> list[Candidate]:
    """Candidates of one source, by its `scanner` kind; query variants that failed are noted in
    `unavailable`."""
    if k["scanner"] == "github-search":
        candidates, errors = remote_search.search_github(query, catalog.strong_pairs(query))
        if errors:
            unavailable[f"{k['name']} ({len(errors)} variants)"] = "; ".join(errors)[:300]
        return candidates
    scanner = {
        "hn": remote_search.search_hn,
        "catalog": lambda s: needs.scan_catalog(s, unavailable),  # + need texts (RRF)
        "starred": remote_search.search_starred,
        "npm": lambda s: remote_search.search_packages(s, "npm"),
        "crates": lambda s: remote_search.search_packages(s, "crates"),
    }.get(k["scanner"])
    if scanner:
        return scanner(query)
    if k["scanner"] == "brew":
        candidates, remark = homebrew.search_brew(term_groups(query, remote_search.dictionary()))
        if remark:  # key with "/": a note, not "unavailable" in the measurement (stale cache)
            unavailable[f"{k['name']}/cache"] = remark
        return candidates
    path = f"repos/{github_urls.repo_name(k['url'])}/readme"
    return search_list(once(repr(("list", path)), lambda: github(path, raw=True)), query)


def scan(
    query: str, area: str | None = None, starred: bool = False, model: expansion.Model = True
) -> Result:
    """Registry first, then the external sources; a query of more than one word takes the model
    path (`model`: on, off, a ready suggestion, or `expansion.ModelPlan` with the caller's spec;
    the reason is written when it is off). Returns query, registry_matches, sources_checked,
    unavailable, candidates, model, ... Inside one run the same network request goes out once."""
    data, plan = registry.load(), expansion.ModelPlan.build(model)

    def single(q: str) -> Result:
        return _scan(data, q, area, starred)

    with run_scope(), search_budget.record() as search:
        if not plan.off and (plan.given is not None or expansion.needs_model(query)):
            # the original query leaves a share of the search budget to the sub-queries
            with search_budget.with_model(query):
                result = expansion.expand(query, single, plan=plan)
            if "model" in result["sources_checked"]:  # sub-queries were light: once on the union
                slots.local_list_counts(result["candidates"])
                enrich.ecosystem(result["candidates"], result["unavailable"])
        else:
            result = need_spec.without_model(query, single, plan.given)
            if expansion.needs_model(query):
                result["model"] = "model unavailable: off (--no-model)"
        web_search.add(result, query, plan.web)  # `BUILTALREADY_WEB` or `--deep`; empty when off
        enrich.refresh(result)  # today's name and metrics: a renamed repository shows once
        result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
        # without a judge there is no verdict, and the result is still complete
        judged = not plan.off and need_spec.is_enabled(plan.deep)
        progress.progress("scoring: deps.dev, quality")
        depsdev = any(k["scanner"] == "depsdev" for k in select_sources(data, area))
        score = (result["candidates"], result["sources_checked"], result["unavailable"])
        # the deps.dev score runs together with the hub index slots (`beside`)
        side = functools.partial(enrich.score_all, *score) if depsdev else None
        slots.add(result, query, "deep" if plan.deep else "pool" if judged else "", side)
        if judged:
            enrich.refresh(result, pool_names(result))  # channel candidates added later show once
            github_batch.prefetch_readmes(pool_names(result))  # READMEs for the judge, in a batch
            judge.evaluate(result, deep=plan.deep)
        registry_match.mark(data, result)
    return _finish(result, query, search)


def _finish(result: Result, query: str, search: dict[str, list[str]]) -> Result:
    """Search counts, GitHub allowance (one reason), the warning for a non-English query without a
    model, and the reasons why the result is incomplete."""
    if search["used"] or search["skipped"]:
        result["searches"] = {"summary": search_budget.summary(search), **search}  # to JSON
    github_allowance.process(result)  # allowance used up: one reason, not a note per candidate
    if query_conditions.is_non_english(query) and "model" not in result["sources_checked"]:
        # the dictionary is English
        result.setdefault("extra_incomplete", []).append(NON_ENGLISH_WARNING)
    result["incomplete_reasons"] = render.incomplete_reasons(result)
    result["incomplete"] = bool(result["incomplete_reasons"])
    return result


def pool_names(result: Result) -> list[str]:
    """Names in the judge pool whose READMEs are read ahead: the first `judging.POOL` candidates
    and the web, hub and channel names (the exact pool is built in `judge`)."""
    extras = [w["name"] for w in (result.get("web") or {}).get("candidates", [])]
    extras += [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    return [a["name"] for a in result["candidates"][: judging.POOL]] + [
        e for e in extras if isinstance(e, str)
    ]


def _from_sources(
    scanned: list[dict[str, Any]], query: str
) -> tuple[dict[str, Candidate], list[str], dict[str, str], dict[str, str]]:
    """Scan the sources concurrently and merge the results in source order (the output equals a
    sequential run): (candidates, examined, unavailable, not_applicable). The error of one
    source, even an unexpected one, drops only that source."""
    candidates, examined, unavailable, not_applicable = {}, [], {}, {}
    notes: list[dict[str, str]] = [{} for _ in scanned]
    results = concurrency.run_concurrently(
        [functools.partial(scan_source, k, query, n) for k, n in zip(scanned, notes, strict=True)]
    )
    for k, result, remark in zip(scanned, results, notes, strict=True):
        unavailable |= remark
        try:
            add_candidates(candidates, result.result(), k["name"])
            examined.append(k["name"])
        except NotApplicable as error:  # the source rejected this query: not a failure
            not_applicable[k["name"]] = str(error)[:120]
        except Unavailable as error:
            unavailable[k["name"]] = str(error)
        except FORMAT_ERRORS as error:
            unavailable[k["name"]] = f"unexpected response format ({type(error).__name__})"
        except errors.INTERNAL_ERRORS as error:
            unavailable[k["name"]] = errors.reason_of(error)
    return candidates, examined, unavailable, not_applicable


def _scan(data: dict[str, Any], query: str, area: str | None, starred: bool) -> Result:
    """Scan of one query without the model (`scan` adds the deps.dev score and the registry
    marks later)."""
    progress.progress(f"searching: {query[:60]}")
    selected = select_sources(data, area)
    extras = [{"name": "starred", "scanner": "starred"}] if starred else []
    scanned = [k for k in selected if k["scanner"] not in ("depsdev", "ecosystems")] + extras
    candidates, examined, unavailable, not_applicable = _from_sources(scanned, query)
    progress.progress(f"enriching: {len(candidates)} candidates")
    light = search_budget.is_light(query)  # a model sub-query only collects candidates
    absent = (
        []
        if light and github_allowance.is_throttled()
        else enrich.enrich_all(candidates, unavailable)
    )
    catalog.fill_from_catalog(candidates, absent)
    term, today = term_groups(query, remote_search.dictionary()), datetime.now(UTC).date()
    enrich.read_readmes({} if light else candidates, term, unavailable)
    neighbor = (
        []
        if light
        else catalog.scan_neighbors(query, candidates, term, (examined, unavailable, absent))
    )
    in_order = rank_all(candidates.values(), term, today)
    if not light and any(k["scanner"] == "ecosystems" for k in selected):
        slots.local_list_counts(in_order)
        enrich.ecosystem(in_order, unavailable)
        in_order = rank_all(in_order, term, today)
    return {
        "query": query,
        "registry_matches": registry_match.find_in_registry(data, query),
        "sources_checked": examined,
        "unavailable": unavailable,
        "not_found": absent,
        "not_applicable": not_applicable,
        "neighbors": neighbor,
        "candidates": in_order,
        "model": "",
    }
