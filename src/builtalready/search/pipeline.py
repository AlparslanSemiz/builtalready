"""One search, step by step (`scan`; the command line is `cli.find`).

1. Scan: your registry and the sources of `sources.toml`, enriched and ranked (`_scan`). Unless
   the model is off, a query of more than one word also gets model queries and tool names, each
   scanned or looked up and fused into the list (`llm.expansion`).
2. Web search by two model families, when asked for (`llm.web_search`).
3. Today's names and measures (`enrich.refresh`); dead tools move down.
4. The extra channels: local files of small and new tools (`slots`, without a model `semantic`).
5. The check against the need: the judge in a deep search (`llm.judge`), else the short
   relevance check (`llm.relevance`).
6. Scorecard and package names (`scoring`), then little-used rows last (`last_order`).
7. Registry marks, names the model made up, counts and the reasons why it is incomplete.

Nothing is written to the repository and no shell runs; a source that fails becomes
"unavailable" and no value is made up."""

import functools
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import REPO_NAME, add_candidates, search_list
from builtalready.core.judgment import judging
from builtalready.core.need import query_conditions
from builtalready.core.result import Result, incomplete_reasons, not_found
from builtalready.core.selection import name_guesses
from builtalready.core.selection.ranking import demote_dead, rank_all, term_groups
from builtalready.core.texts import github_urls
from builtalready.infra import concurrency, errors, progress
from builtalready.infra.disk_cache import github, once, run_scope
from builtalready.infra.net import FORMAT_ERRORS, NotApplicable, Unavailable
from builtalready.llm import expansion, judge, need_spec, relevance, web_search
from builtalready.search import last_order, prescan, registry_match, scoring, semantic, slots
from builtalready.sources import enrich, registry, remote_search
from builtalready.sources.github import github_allowance, search_budget
from builtalready.sources.local import catalog, needs
from builtalready.sources.registries import ecosystems, homebrew

__all__ = ["REPO_NAME", "Unavailable"]  # tests and callers import them from here
NON_ENGLISH_WARNING = (
    "a non-English query is weak without a model, ask in English (the model is off or unavailable)"
)
# output of `scan`: query, registry_matches, sources_checked, candidates, ... (goes to JSON)


def scan(
    query: str, area: str | None = None, starred: bool = False, model: expansion.Model = True
) -> Result:
    """Registry first, then the external sources; a query of more than one word takes the model
    path (`model`: on, off, a ready suggestion, or `expansion.ModelPlan` with the caller's spec;
    the reason is written when it is off). Returns query, registry_matches, sources_checked,
    unavailable, candidates, model, ... Inside one run the same network request goes out once."""
    data, plan = registry.load(), expansion.ModelPlan.build(model)

    def scan_one(variant: str) -> Result:
        return _scan(data, variant, area, starred)

    judged = need_spec.is_enabled(plan.deep)  # the judge needs conditions, also for one word
    # a quick search with the relevance check: the keyword channels read every query of the run
    checked = not judged and relevance.is_enabled()
    ahead = prescan.Ahead(plan.deep or not judged, query if checked else "")
    with run_scope(), search_budget.record() as budget, ahead:
        result = _search(query, scan_one, plan, ahead)
        depsdev = any(source["scanner"] == "depsdev" for source in select_sources(data, area))
        _verify(result, plan, ahead, depsdev)
        registry_match.mark(data, result)
        _unresolved(result)
    return _finish(result, query, budget)


def _search(
    query: str,
    scan_one: Callable[[str], Result],
    plan: expansion.ModelPlan,
    ahead: prescan.Ahead,
) -> Result:
    """Step 1: the list, with the model's queries and names unless the model is off or the query
    is one word without a spec."""
    judged = need_spec.is_enabled(plan.deep)
    if not plan.off and (plan.given is not None or judged or expansion.needs_model(query)):
        # the original query leaves a share of the search budget to the sub-queries
        with search_budget.with_model(query):
            result = expansion.expand(query, scan_one, plan=plan._replace(on_query=ahead.start))
        if "model" in result["sources_checked"]:  # sub-queries were light: once on the union
            slots.local_list_counts(result["candidates"])
            ecosystems.add(result["candidates"], result["unavailable"])
        return result
    result = need_spec.without_model(query, scan_one, plan.given)
    if expansion.needs_model(query):
        result["model"] = "model unavailable: off (--no-model)"
    return result


def _verify(result: Result, plan: expansion.ModelPlan, ahead: prescan.Ahead, depsdev: bool) -> None:
    """Steps 2 to 6: web search, today's measures, extra channels, the check against the need,
    Scorecard and package names (`depsdev`: is deps.dev among the sources?), last order."""
    # `BUILTALREADY_WEB` or `--deep`; `--no-model` keeps the need away from the web models too
    web_search.add(result, result["query"], None if plan.off else plan.web, plan.off)
    enrich.refresh(result)  # today's name and metrics: a renamed repository shows once
    result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
    judged = not plan.off and need_spec.is_enabled(plan.deep)
    modelled = "model" in result["sources_checked"]
    _add_channels(result, plan, ahead, judged)
    if judged:
        _judge(result, plan.deep)
    elif modelled:
        _check_relevance(result)
    if depsdev:
        scoring.add(result)
    if not judged:  # only now are stars, downloads and package facts final
        last_order.apply(result, depsdev)


def _add_channels(
    result: Result, plan: expansion.ModelPlan, ahead: prescan.Ahead, judged: bool
) -> None:
    """Step 4: the extra channels take slots; a quick search without a model fuses the semantic
    index into the list instead, if there is one."""
    query = result["query"]
    modelled = "model" in result["sources_checked"]
    if not (modelled or judged) and semantic.applies(query):
        semantic.fuse(result, query)
        result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
        return
    mode = "deep" if plan.deep else "pool" if judged else "check" if modelled else ""
    early = ahead if modelled else None  # without a model answer nothing was started
    slots.add(result, need_spec.channel_query(query, result), mode, early)


def _judge(result: Result, deep: bool) -> None:
    """Step 5 of a judged search. If the judge breaks, the list is kept and the result is
    incomplete."""
    enrich.refresh(result, pool_names(result))  # channel candidates added later show once
    try:
        judge.evaluate(result, deep=deep)
    except errors.ERRORS as error:
        result["judge"] = {"verdict": None, "reason": f"judge: {errors.reason_of(error)}"}


def _check_relevance(result: Result) -> None:
    """Step 5 of a quick search with a model: one short question about which candidates help."""
    progress.progress("checking: which candidates do the job")
    today = datetime.now(UTC).date()
    relevance.sort(result, today)
    enrich.refresh(result)  # candidates of the channels come with stale measures
    result["candidates"] = demote_dead(result["candidates"], today)


def _unresolved(result: Result) -> None:
    """Unjudged search: the model's names that no candidate stands for, for the "unverified" line
    (a judged search checks `owner/name` guesses on GitHub itself: `judge.name_guesses`)."""
    if "judge" in result or not result.get("model_names"):
        return
    known = [*not_found(result), *(item["name"] for item in result.get("unverified", []))]
    for candidate in result["candidates"]:
        packages = [p["name"] for p in candidate.get("packages") or [] if p["confirmed_by"]]
        known += [candidate["name"], *packages, *filter(None, [candidate.get("moved_to")])]
    if names := name_guesses.unresolved(result.get("model_names", []), known):
        result["unresolved_names"] = names


def _finish(result: Result, query: str, budget: dict[str, list[str]]) -> Result:
    """Search counts, GitHub allowance (one reason), the warning for a non-English query without a
    model, whether stated conditions stayed unchecked, and the reasons why the result is
    incomplete."""
    if budget["used"] or budget["skipped"]:
        result["searches"] = {"summary": search_budget.summary(budget), **budget}  # to JSON
    github_allowance.process(result)  # allowance used up: one reason, not a note per candidate
    github_allowance.quota_used_up(result)  # quota waits used up: one reason, not one per query
    if query_conditions.is_non_english(query) and "model" not in result["sources_checked"]:
        # the dictionary is English
        result.setdefault("extra_incomplete", []).append(NON_ENGLISH_WARNING)
    spec = result.get("spec") or {}
    stated = query_conditions.states_condition(query) or spec.get("must") or spec.get("must_not")
    if "judge" not in result and stated:
        result["conditions_checked"] = False
    result["incomplete_reasons"] = incomplete_reasons(result)
    result["incomplete"] = bool(result["incomplete_reasons"])
    return result


def pool_names(result: Result) -> list[str]:
    """Names in the judge pool: the first `judging.POOL` candidates and the web, hub, channel and
    found model names (the exact pool is built in `judge`)."""
    web = (result.get("web") or {}).get("candidates", [])
    extras = [web_candidate["name"] for web_candidate in web]
    extras += [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    extras += (result.get("name_guesses") or {}).get("found", [])  # the judge takes them anywhere
    return [candidate["name"] for candidate in result["candidates"][: judging.POOL]] + [
        name for name in extras if isinstance(name, str)
    ]


def select_sources(data: registry.Registry, area: str | None = None) -> list[dict[str, Any]]:
    """The sources to scan: the general ones and those of `--area`."""
    return [source for source in data["sources"] if {"general", area} & set(registry.areas(source))]


def scan_source(source: dict[str, Any], query: str, unavailable: dict[str, str]) -> list[Candidate]:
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
    path = f"repos/{github_urls.repo_name(source['url'])}/readme"
    return search_list(once(repr(("list", path)), lambda: github(path, raw=True)), query)


def _from_sources(
    scanned: list[dict[str, Any]], query: str
) -> tuple[dict[str, Candidate], list[str], dict[str, str], dict[str, str]]:
    """Scan the sources concurrently and merge the results in source order (the output equals a
    sequential run): (candidates, examined, unavailable, not_applicable). The error of one
    source, even an unexpected one, drops only that source."""
    candidates: dict[str, Candidate] = {}
    examined: list[str] = []
    unavailable: dict[str, str] = {}
    not_applicable: dict[str, str] = {}
    notes: list[dict[str, str]] = [{} for _ in scanned]
    futures = concurrency.run_concurrently(
        [
            functools.partial(scan_source, source, query, source_notes)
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


def _scan(data: dict[str, Any], query: str, area: str | None, starred: bool) -> Result:
    """Scan of one query without the model (`scan` adds the deps.dev score and the registry
    marks later)."""
    progress.progress(f"searching: {query[:60]}")
    selected = select_sources(data, area)
    extras = [{"name": "starred", "scanner": "starred"}] if starred else []
    scanned = [
        source for source in selected if source["scanner"] not in ("depsdev", "ecosystems")
    ] + extras
    candidates, examined, unavailable, not_applicable = _from_sources(scanned, query)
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
        report = (examined, unavailable, absent)
        neighbors = catalog.scan_neighbors(query, candidates, groups, report)
    in_order = rank_all(candidates.values(), groups, today)
    if not light and any(source["scanner"] == "ecosystems" for source in selected):
        slots.local_list_counts(in_order)
        ecosystems.add(in_order, unavailable)
        in_order = rank_all(in_order, groups, today)
    return {
        "query": query,
        "registry_matches": registry_match.find_in_registry(data, query),
        "sources_checked": examined,
        "unavailable": unavailable,
        "not_found": absent,
        "not_applicable": not_applicable,
        "neighbors": neighbors,
        "candidates": in_order,
        "model": "",
    }
