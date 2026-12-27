"""One search, step by step (`scan`; the command line is `cli.find`).

1. Scan: your registry and the sources of `sources.toml`, enriched and ranked (`one_query`). Unless
   the model is off, a query of more than one word also gets model queries and tool names, each
   scanned or looked up and fused into the list (`llm.expansion`).
2. Web search by two model families, when asked for (`llm.web_search`).
3. Today's names and measures (`enrich.refresh`); dead tools move down.
4. The extra channels: local files of small and new tools (`slots`, without a model `semantic`).
5. The check against the need: the judge in a deep search (`llm.judge`), else the short relevance
   check (`llm.relevance`).
6. Scorecard and package names (`scoring`), then little-used rows last (`last_order`).
7. Registry marks, names the model made up, counts and the reasons why it is incomplete.

Nothing is written to the repository and no shell runs; a source that fails becomes "unavailable"
and no value is made up."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import NamedTuple

from builtalready.core.judgment import judging
from builtalready.core.need import query_conditions
from builtalready.core.result import (
    FIRST_ROWS,
    Result,
    incomplete_reasons,
    model_answered,
    not_found,
    note_no_model,
)
from builtalready.core.selection import name_guesses
from builtalready.core.selection.ranking import demote_dead
from builtalready.infra import errors, progress
from builtalready.infra.disk_cache import run_scope
from builtalready.llm import expansion, judge, need_spec, relevance, web_search
from builtalready.search import (
    last_order,
    one_query,
    own_registry_match,
    prescan,
    readme_proof,
    scoring,
    semantic,
    slots,
)
from builtalready.sources import enrich, license_files, own_registry
from builtalready.sources.github import github_allowance, search_budget
from builtalready.sources.local import hub_index
from builtalready.sources.registries import (
    ecosystems,
    fitting_packages,
    package_use,
    windows_packages,
)

NON_ENGLISH_WARNING = (
    "a non-English query is weak without a model, ask in English (the model is off or unavailable)"
)


class RunMode(NamedTuple):
    """What was asked and how deep this run looks; decided once, before the first request."""

    plan: expansion.ModelPlan
    judge_wanted: bool  # a deep search, or the settings ask for the judge (it needs a model)
    judged: bool  # the judge runs: wanted, and the model is not off
    relevance_wanted: bool  # a quick search that will ask the model which candidates help

    @classmethod
    def of(cls, plan: expansion.ModelPlan) -> "RunMode":
        """Read the mode from the plan and the settings."""
        wanted = need_spec.is_enabled(plan.deep)  # the judge needs conditions, also for one word
        return cls(plan, wanted, wanted and not plan.off, not wanted and relevance.is_enabled())


def scan(
    query: str,
    options: one_query.SearchOptions = one_query.DEFAULT_OPTIONS,
    model: expansion.Model = True,
) -> Result:
    """Registry first, then the external sources (`options`: which ones); a query of more than one
    word takes the model path (`model`: on, off, a ready suggestion, or `expansion.ModelPlan` with
    the caller's spec; the reason is written when it is off). Inside one run the
    same network request goes out once."""
    data, plan = own_registry.load(), expansion.ModelPlan.build(model)

    refused = need_spec.search_text(query).refused

    def search_variant(variant: str) -> Result:
        # every search passes here: what the need refuses by name leaves the machine on no path
        text = query_conditions.without_exclusions(variant, refused) if refused else variant
        return one_query.search_one_query(data, text, options)

    mode = RunMode.of(plan)
    # a quick search with the relevance check: the keyword channels read every query of the run
    checked_query = query if mode.relevance_wanted else ""
    ahead = prescan.Ahead(plan.deep or not mode.judge_wanted, checked_query)
    with run_scope(), search_budget.record() as budget, ahead:
        result = _search_with_model_queries(query, search_variant, mode, ahead)
        sources = one_query.select_sources(data, options.area)
        depsdev = any(source["scanner"] == "depsdev" for source in sources)
        _search_the_web(result, mode.plan)
        _refresh_and_demote(result, datetime.now(UTC).date())
        modelled = model_answered(result)
        _add_extra_channels(result, mode, ahead)
        _check_against_the_need(result, mode, modelled)
        _score_and_order(result, depsdev)
        license_files.add(result)
        if not _has_verdict(result):
            readme_proof.add(result, query)
        fitting_packages.choose(result["candidates"], query)
        package_use.count_installed(result["candidates"])  # `choose` can name another one
        package_use.add_registry_facts(result["candidates"])
        windows_packages.add(result["candidates"][:FIRST_ROWS])
        package_use.note(result["candidates"])
        own_registry_match.mark(data, result)
        _list_made_up_names(result)
    return _note_incompleteness(result, query, budget)


def _search_with_model_queries(
    query: str,
    search_variant: Callable[[str], Result],
    mode: RunMode,
    ahead: prescan.Ahead,
) -> Result:
    """Step 1, scan: the list, with the model's queries and tool names unless the model is off or
    the query is one word without a spec."""
    plan = mode.plan
    wanted = plan.given is not None or mode.judge_wanted or expansion.needs_model(query)
    if not plan.off and wanted:
        # the original query leaves a share of the search budget to the sub-queries
        with search_budget.with_model(query):
            result = expansion.expand(
                query, search_variant, plan=plan._replace(on_query=ahead.start)
            )
        if model_answered(result):  # sub-queries were light: package facts once, on the union
            hub_index.count_awesome_lists(result["candidates"])
            ecosystems.add_package_facts(result["candidates"], result["unavailable"])
        return result
    if skipped := "" if plan.off else expansion.not_asked(query):
        progress.progress(skipped)
    result = need_spec.without_model(query, search_variant, plan.given)
    if expansion.needs_model(query):
        note_no_model(result, "off", "off (--no-model)")
    elif skipped:
        result["model"] = skipped
    return result


def _search_the_web(result: Result, plan: expansion.ModelPlan) -> None:
    """Step 2, web search (`BUILTALREADY_WEB` or `--deep`). `--no-model` keeps the need away from
    the web models too."""
    requested = None if plan.off else plan.web
    web_search.add_web_candidates(result, result["query"], requested, plan.off)


def _refresh_and_demote(result: Result, today: date) -> None:
    """Step 3, today's names and measures (a renamed repository shows once); dead tools move
    down ten live places."""
    progress.progress("refreshing: today's names and measures")
    enrich.refresh(result)
    result["candidates"] = demote_dead(result["candidates"], today)


def _add_extra_channels(result: Result, mode: RunMode, ahead: prescan.Ahead) -> None:
    """Step 4, the extra channels: they take slots; a quick search without a model fuses the
    semantic index into the list instead, if there is one."""
    progress.progress("channels: small and new tools")
    query = result["query"]
    modelled = model_answered(result)
    if not (modelled or mode.judged) and semantic.applies(query):
        semantic.fuse(result, query)
        result["candidates"] = demote_dead(result["candidates"], datetime.now(UTC).date())
        return
    early = ahead if modelled else None  # without a model answer nothing was started
    channel_query = need_spec.channel_query(query, result)
    slots.add_channel_candidates(result, channel_query, _slot_mode(mode, modelled), early)


def _slot_mode(mode: RunMode, modelled: bool) -> slots.Mode:
    """Return which pool the channel candidates also go to (see `slots.add_channel_candidates`)."""
    if mode.plan.deep:
        return "deep"
    if mode.judged:
        return "pool"
    if modelled:
        return "check"
    return ""


def _check_against_the_need(result: Result, mode: RunMode, modelled: bool) -> None:
    """Step 5, the check against the need: the judge, else the short relevance check."""
    if mode.judged:
        _judge(result, mode.plan.deep)
    elif mode.plan.deep:  # `--no-model`
        result["judge"] = {"verdict": None, "reason": "a deep search needs a model, and it is off"}
    elif modelled:
        _check_relevance(result)


def _judge(result: Result, deep: bool) -> None:
    """The judged check. If the judge breaks, the list is kept and the result is incomplete."""
    # the pool reaches below the first rows: give those candidates today's measures too
    enrich.refresh(result, pool_names(result))
    try:
        judge.evaluate(result, deep=deep)
    except errors.ERRORS as error:
        result["judge"] = {"verdict": None, "reason": f"judge: {errors.reason_of(error)}"}
    if not _has_verdict(result):
        relevance.keep_order_of_match(result)


def _has_verdict(result: Result) -> bool:
    """Tell whether a judge answered: planned is not done."""
    return bool((result.get("judge") or {}).get("verdict"))


def _check_relevance(result: Result) -> None:
    """The quick check: one short question about which candidates help. The answer gives a new
    order, and candidates of the channels come with stale measures, so names, measures and dead
    tools are looked at again. A dead tool that the answer left where it was moves down twice."""
    progress.progress("checking: which candidates do the job")
    today = datetime.now(UTC).date()
    relevance.sort(result, today)
    _refresh_and_demote(result, today)


def _score_and_order(result: Result, depsdev: bool) -> None:
    """Step 6, Scorecard and package names (`depsdev`: is deps.dev among the sources?), then
    little-used rows last."""
    last_order.count_use(result)
    if depsdev:
        scoring.add_scorecard_and_packages(result)
        package_use.count_installed(result["candidates"])
    if not _has_verdict(result):  # only now are stars, downloads and package facts final
        last_order.apply(result, depsdev)


def _list_made_up_names(result: Result) -> None:
    """Step 7, in an unjudged search: the model's names that no candidate stands for, for the
    "unverified" line (a judged search checks `owner/name` guesses on GitHub itself:
    `judge.name_guesses`)."""
    if "judge" in result or not result.get("model_names"):
        return
    known = [*not_found(result), *(item["name"] for item in result.get("unverified", []))]
    for candidate in result["candidates"]:
        packages = [p["name"] for p in candidate.get("packages") or [] if p["confirmed_by"]]
        # "Tandoor Recipes" is TandoorRecipes/recipes
        known += [
            candidate["name"],
            candidate["name"].split("/")[0],
            candidate["name"].replace("/", " "),  # "Silktide Consent Manager"
            *packages,
            *filter(None, [candidate.get("moved_to")]),
            str(candidate.get("description") or ""),  # mlang/bmc is "Braille Music Compiler"
        ]
    if names := name_guesses.unresolved(result.get("model_names", []), known):
        result["unresolved_names"] = names


def _note_incompleteness(result: Result, query: str, budget: dict[str, list[str]]) -> Result:
    """The end of step 7: search counts, GitHub allowance (one reason), the warning for a
    non-English query without a model, whether stated conditions stayed unchecked, and the reasons
    why the result is incomplete."""
    if budget["used"] or budget["skipped"]:
        result["searches"] = {  # to JSON
            "summary": search_budget.summary(budget),
            "used": budget["used"],
            "skipped": budget["skipped"],
        }
    # allowance used up: one reason, not a note per candidate
    github_allowance.collapse_exhausted_notes(result)
    # quota waits used up: one reason, not one per query
    github_allowance.collapse_refused_quota_notes(result)
    if query_conditions.is_non_english(query) and not model_answered(result):
        # the dictionary is English
        result.setdefault("extra_incomplete", []).append(NON_ENGLISH_WARNING)
    if not _has_verdict(result) and _states_condition(result, query):
        result["conditions_checked"] = False
    result["incomplete_reasons"] = incomplete_reasons(result)
    result["incomplete"] = bool(result["incomplete_reasons"])
    return result


def _states_condition(result: Result, query: str) -> bool:
    """Tell whether the need or the caller's spec states a condition; one that only the model
    assumed is not stated."""
    spec = result.get("spec") or {}
    conditions = [*spec.get("must", []), *spec.get("must_not", [])]
    return query_conditions.states_condition(query) or any(
        condition.get("origin") != "assumed" for condition in conditions
    )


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
