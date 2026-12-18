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

from builtalready.core import (
    github_urls,
    judging,
    name_guesses,
    query_conditions,
    render,
    use_order,
)
from builtalready.core.parsing import REPO_NAME, Candidate, add_candidates, search_list
from builtalready.core.ranking import demote_dead, rank_all, term_groups
from builtalready.infra import concurrency, errors, progress
from builtalready.infra.disk_cache import github, once, run_scope
from builtalready.infra.net import FORMAT_ERRORS, NotApplicable, Unavailable
from builtalready.llm import expansion, judge, need_spec, relevance, web_search
from builtalready.search import prescan, registry_match, semantic, slots
from builtalready.sources import (
    catalog,
    deps_dev,
    ecosystems,
    enrich,
    github_allowance,
    homebrew,
    needs,
    package_names,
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


def scan(
    query: str, area: str | None = None, starred: bool = False, model: expansion.Model = True
) -> Result:
    """Registry first, then the external sources; a query of more than one word takes the model
    path (`model`: on, off, a ready suggestion, or `expansion.ModelPlan` with the caller's spec;
    the reason is written when it is off). Returns query, registry_matches, sources_checked,
    unavailable, candidates, model, ... Inside one run the same network request goes out once."""
    data, plan = registry.load(), expansion.ModelPlan.build(model)

    def single(variant: str) -> Result:
        return _scan(data, variant, area, starred)

    judged = need_spec.is_enabled(plan.deep)  # the judge needs conditions, also for one word
    # a quick search with the relevance check: the keyword channels read every query of the run
    checked = not judged and relevance.is_enabled()
    ahead = prescan.Ahead(plan.deep or not judged, query if checked else "")
    with run_scope(), search_budget.record() as budget, ahead:
        if not plan.off and (plan.given is not None or judged or expansion.needs_model(query)):
            # the original query leaves a share of the search budget to the sub-queries
            with search_budget.with_model(query):
                result = expansion.expand(query, single, plan=plan._replace(on_query=ahead.start))
            if "model" in result["sources_checked"]:  # sub-queries were light: once on the union
                slots.local_list_counts(result["candidates"])
                ecosystems.add(result["candidates"], result["unavailable"])
        else:
            result = need_spec.without_model(query, single, plan.given)
            if expansion.needs_model(query):
                result["model"] = "model unavailable: off (--no-model)"
        sources = select_sources(data, area)
        _verify(result, plan, ahead, any(source["scanner"] == "depsdev" for source in sources))
        registry_match.mark(data, result)
        _unresolved(result)
    return _finish(result, query, budget)


def _unresolved(result: Result) -> None:
    """Unjudged search: the model's names that no candidate stands for, for the "unverified" line
    (a judged search checks `owner/name` guesses on GitHub itself: `judge.name_guesses`)."""
    if "judge" in result or not result.get("model_names"):
        return
    known = [*render.not_found(result), *(item["name"] for item in result.get("unverified", []))]
    for candidate in result["candidates"]:
        packages = [p["name"] for p in candidate.get("packages") or [] if p["confirmed_by"]]
        known += [candidate["name"], *packages, *filter(None, [candidate.get("moved_to")])]
    if names := name_guesses.unresolved(result["model_names"], known):
        result["unresolved_names"] = names


def _verify(result: Result, plan: expansion.ModelPlan, ahead: prescan.Ahead, depsdev: bool) -> None:
    """The steps after the search: web search and judge (if asked for), today's measures, extra
    channels, Scorecard and package names (`depsdev`: is deps.dev among the sources?)."""
    query = result["query"]
    web_search.add(result, query, plan.web)  # `BUILTALREADY_WEB` or `--deep`; empty when off
    enrich.refresh(result)  # today's name and metrics: a renamed repository shows once
    result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
    judged = not plan.off and need_spec.is_enabled(plan.deep)
    modelled = "model" in result["sources_checked"]
    if modelled or judged or not semantic.applies(query):
        mode = "deep" if plan.deep else "pool" if judged else "check" if modelled else ""
        early = ahead if modelled else None  # without a model answer nothing was started
        slots.add(result, need_spec.channel_query(query, result), mode, early)
    else:
        semantic.fuse(result, query)
        result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
    if judged:
        enrich.refresh(result, pool_names(result))  # channel candidates added later show once
        try:
            judge.evaluate(result, deep=plan.deep)
        except errors.ERRORS as error:  # the list is kept; the result is incomplete
            result["judge"] = {"verdict": None, "reason": f"judge: {errors.reason_of(error)}"}
    elif modelled:
        progress.progress("checking: which candidates do the job")
        today = datetime.now(UTC).date()
        relevance.sort(result, today)
        enrich.refresh(result)  # candidates of the channels come with stale measures
        result["candidates"] = demote_dead(result["candidates"], today)
    if depsdev:
        _score(result)
    if not judged:  # only now are stars, downloads and package facts final
        _last_order(result, depsdev)


def _last_order(result: Result, depsdev: bool) -> None:
    """Little-used rows last inside their group (`use_order`). A row that this moves up into the
    first rows gets the facts that `_score` gave the rows there (Scorecard, packages, images);
    rows that were there already are not asked again. No second pass is needed: only rows that
    are not little used move up, and new facts can only add signs of use."""
    before = result["candidates"]
    after = use_order.little_used_last(before, datetime.now(UTC).date())
    result["candidates"] = after
    if not depsdev:
        return
    scored = _newcomers(deps_dev.first_repos(after), deps_dev.first_repos(before))
    named = _newcomers(after[: package_names.CHECKED], before[: package_names.CHECKED])
    notes: dict[str, str] = {}  # a failure here does not make the whole source unavailable
    answers = concurrency.run_concurrently(
        [
            functools.partial(deps_dev.score_all, scored, [], notes),
            functools.partial(package_names.add, named, result["unavailable"]),
        ]
    )
    for answer in answers:
        try:
            answer.result()
        except errors.ERRORS as error:
            result["unavailable"]["packages/names"] = errors.reason_of(error)
    result["unavailable"] |= {key: note for key, note in notes.items() if key != "deps.dev"}


def _newcomers(rows: list[Candidate], earlier: list[Candidate]) -> list[Candidate]:
    """The rows that are not among `earlier` (the same row object, not an equal one)."""
    seen = {id(row) for row in earlier}
    return [row for row in rows if id(row) not in seen]


def _score(result: Result) -> None:
    """deps.dev facts for the final order: Scorecard and package names, at the same time. The
    names that `registry_match.mark` reads next are fetched meanwhile (kept for the run)."""
    progress.progress("scoring: deps.dev, packages")
    candidates, unavailable = result["candidates"], result["unavailable"]
    stale = [tool for tool in candidates[: render.SHOWN] if tool.get("catalog_stale")]
    scores, names, _ = concurrency.run_concurrently(
        [
            functools.partial(
                deps_dev.score_all, candidates, result["sources_checked"], unavailable
            ),
            functools.partial(package_names.add, candidates, unavailable),
            functools.partial(enrich.moved_repos, stale),
        ]
    )
    scores.result()
    try:
        names.result()
    except errors.ERRORS as error:
        unavailable["packages/names"] = errors.reason_of(error)


def _finish(result: Result, query: str, budget: dict[str, list[str]]) -> Result:
    """Search counts, GitHub allowance (one reason), the warning for a non-English query without a
    model, and the reasons why the result is incomplete."""
    if budget["used"] or budget["skipped"]:
        result["searches"] = {"summary": search_budget.summary(budget), **budget}  # to JSON
    github_allowance.process(result)  # allowance used up: one reason, not a note per candidate
    github_allowance.quota_used_up(result)  # quota waits used up: one reason, not one per query
    if query_conditions.is_non_english(query) and "model" not in result["sources_checked"]:
        # the dictionary is English
        result.setdefault("extra_incomplete", []).append(NON_ENGLISH_WARNING)
    result["incomplete_reasons"] = render.incomplete_reasons(result)
    result["incomplete"] = bool(result["incomplete_reasons"])
    return result


def pool_names(result: Result) -> list[str]:
    """Names in the judge pool: the first `judging.POOL` candidates and the web, hub and channel
    names (the exact pool is built in `judge`)."""
    extras = [
        web_candidate["name"] for web_candidate in (result.get("web") or {}).get("candidates", [])
    ]
    extras += [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    return [candidate["name"] for candidate in result["candidates"][: judging.POOL]] + [
        name for name in extras if isinstance(name, str)
    ]


def _from_sources(
    scanned: list[dict[str, Any]], query: str
) -> tuple[dict[str, Candidate], list[str], dict[str, str], dict[str, str]]:
    """Scan the sources concurrently and merge the results in source order (the output equals a
    sequential run): (candidates, examined, unavailable, not_applicable). The error of one
    source, even an unexpected one, drops only that source."""
    candidates, examined, unavailable, not_applicable = {}, [], {}, {}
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
    absent = (
        []
        if light and github_allowance.is_throttled()
        else enrich.enrich_all(candidates, unavailable)
    )
    catalog.fill_from_catalog(candidates, absent)
    groups, today = term_groups(query, remote_search.dictionary()), datetime.now(UTC).date()
    enrich.read_readmes({} if light else candidates, groups, unavailable)
    neighbors = (
        []
        if light
        else catalog.scan_neighbors(query, candidates, groups, (examined, unavailable, absent))
    )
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
