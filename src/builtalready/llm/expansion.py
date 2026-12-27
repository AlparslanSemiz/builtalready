"""The model path: ask a model for search queries and tool names for a need.

A need with at least two terms, or in another language than English (`needs_model`), goes in one
call to the first family; if that fails (e.g. usage limit), the same prompt goes to the next one
(`routing`). The cache key carries the family, and a fresh answer from one family means the other is
not asked. Only the need text goes into the prompt.

The model gives at most 3 short queries and 8 tool names. Its output is untrusted:
- it is checked against the schema;
- the queries run through our own search, and the lists are fused with RRF (`ranking.fuse`);
- a name only becomes a candidate if it resolves to a repository in the local catalogs or, as
  `owner/name`, is confirmed live on GitHub and passes the gate (`named`).

If the model path cannot be used (no CLI, error, time box, `--no-model`, `BUILTALREADY_NO_MODEL`),
the search goes on and says why."""

import functools
from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import Any, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Part
from builtalready.core.need import query_conditions, search_terms, spec_rules
from builtalready.core.result import (
    ModelState,
    Result,
    drop_not_found,
    merge_notes,
    not_found,
    note_no_model,
)
from builtalready.core.selection import ranking
from builtalready.infra import concurrency, errors, progress
from builtalready.infra.net import NotApplicable
from builtalready.llm import calls, named, need_spec, routing
from builtalready.llm.calls import DEFAULT_TIMEOUT, Answer, ModelOff, ModelUnavailable, Question
from builtalready.sources import remote_search
from builtalready.sources.github import search_budget
from builtalready.sources.local import catalog

PROMPT = (  # bump VERSION when this changes
    "For the software need below, return ONLY a JSON object (no prose, no code fence): "
    '{"queries": [up to 3 short search queries, 2-4 words each, in the vocabulary a tool\'s own '
    "GitHub description/topics would use: canonical category, technical mechanism, alternative "
    'reading], "names": [up to 8 existing open-source tool or library names that satisfy the '
    "need, best first]}. Do not use tools; answer from knowledge.\n\nNeed: "
)
VERSION = "1"
MODEL_MIN_TERMS = 2  # search terms; one word is a name search and skips the model
WAIT_INTERVAL = 10  # seconds of one wait for the model (Ctrl-C acts between two on Windows)


def needs_model(query: str) -> bool:
    """True for at least `MODEL_MIN_TERMS` search terms or a query in another language (the
    dictionary is English only). One English word is a name search. The limit used to be 5 terms,
    but "find duplicate files" put `fzf` first, while the model found the right tools."""
    terms = search_terms.parse_terms(query, remote_search.dictionary())[0]
    return len(terms) >= MODEL_MIN_TERMS or query_conditions.is_non_english(query)


def not_asked(query: str) -> str:
    """The note of a search that asked no model because the need has too few terms; empty if it
    has enough or models are off anyway. A reader takes a sentence for a question to the model,
    but general words and the language ("retry library for python") do not count."""
    if needs_model(query) or calls.is_off():
        return ""
    terms, _ = search_terms.parse_terms(query, remote_search.dictionary())
    counted = f'one search term ("{terms[0]}")' if terms else "no search term"
    return (
        f"model not asked: the need counts as {counted}; "
        "describe the job in more words to ask a model too"
    )


def suggest(
    query: str, ask: Callable[[str], dict] | None = None, fresh: bool = False,
    given: spec_rules.Spec | bool | None = None,
) -> Answer:  # fmt: skip
    """The model's suggestion {"queries", "names"}, a note, the answering family and the failed
    ones (`calls.ask_family`: Codex, then Claude; a given `ask` replaces only the first family).
    If `given` is the caller's spec or True (default: `need_spec.is_enabled()`), the same call
    also returns the spec (schema `spec`, caller's spec in the prompt)."""
    with_spec = need_spec.is_enabled() if given is None else bool(given)
    if with_spec:
        prompt = need_spec.build_prompt(query, given if isinstance(given, dict) else None)
        question = Question(f"spec{need_spec.VERSION}\n{prompt}", prompt, "spec")
    else:
        question = Question(f"{VERSION}\n{query}", PROMPT + query, "suggestion")
    families = routing.in_order("suggestion")

    def asker(family: str) -> Callable[[str], dict]:
        return ask or calls.asker(family, question.schema, DEFAULT_TIMEOUT)

    order = families[:1] if ask else families
    return calls.ask_family(order, functools.partial(calls.family_question, question), asker, fresh)


def _own_failures(found: Result, sub_query: str) -> Result:
    """The result of a sub-query whose failed sources say that only this query lost them: the other
    queries may have reached them."""
    found["unavailable"] = {
        Part(failure, sub_query[:40], sub_query) if isinstance(failure, str) else failure: reason
        for failure, reason in found["unavailable"].items()
    }
    return found


def _sub_queries(
    queries: list[str], scan: Callable[[str], Result], unavailable: Failures
) -> list[Result]:
    """Scan the model queries concurrently; one failing sub-query does not stop the model path."""
    extras = []
    futures = concurrency.run_concurrently(
        [functools.partial(scan, sub_query) for sub_query in queries]
    )
    for sub_query, future in zip(queries, futures, strict=True):
        try:
            extras.append(_own_failures(future.result(), sub_query))
        except errors.ERRORS as error:
            unavailable[Part("model-query", sub_query[:40], sub_query)] = errors.reason_of(error)
    return extras


def _original_and_suggestion(
    query: str,
    scan: Callable[[str], Result],
    ask: Callable[[str], dict] | None,
    provided: dict | None,
) -> tuple[Result, Future[Answer]]:
    """Run the original scan and the model suggestion concurrently (a `provided` suggestion
    skips the model)."""
    if provided is None:
        progress.progress(f"model: asking for suggestions ({routing.who('suggestion')[1]})")
    with concurrency.pool(2) as pool:
        original = pool.submit(need_spec.scan_without_refused, query, scan)
        suggestion = pool.submit(suggest, query, ask) if provided is None else _prepare(provided)
        result = original.result()
        _wait(suggestion)
    return result, suggestion


def _wait(suggestion: Future[Answer]) -> None:
    if not suggestion.done():
        progress.progress(f"waiting for the model (time box per family {DEFAULT_TIMEOUT} s)")
    while not wait([suggestion], timeout=WAIT_INTERVAL).done:
        pass  # the pulse of `progress` goes on


class ModelPlan(NamedTuple):
    """Input from outside: a suggestion taken earlier (all exam arms share one), the caller's
    spec (`--job`, `--spec-json`; the exam's oracle arm) and the requested web family."""

    suggestion: dict | None = None
    given: spec_rules.Spec | None = None
    off: bool = False  # model path off (`--no-model`); the caller's spec still applies
    web: str | None = None  # web search family (`--deep`: both; the exam's web arm)
    deep: bool = False  # `--deep`: the judge's second look
    on_query: Callable[[list[str]], None] | None = None  # gets the model's queries at once

    @classmethod
    def build(cls, model: "Model") -> "ModelPlan":
        """From the `model` argument of `pipeline.scan`: on, off, a suggestion or `ModelPlan`."""
        if isinstance(model, ModelPlan):
            return model
        return cls(model if isinstance(model, dict) else None, None, not model)


Model = bool | dict[str, Any] | ModelPlan  # model on/off, a suggestion, or prepared input


def _with_spec(
    query: str, scan: Callable[[str], Result], ask: Callable[[str], dict] | None, plan: ModelPlan
) -> tuple[Result, Future[Answer]]:
    """With the spec on: first the suggestion (with the spec), then a scan of the need without
    the exclusions, so no exclusion reaches a search query; `query` stays the original text."""
    if plan.suggestion is not None:
        suggestion = _prepare(plan.suggestion)
    else:
        progress.progress(f"model: asking for a spec and names ({routing.who('suggestion')[1]})")
        with concurrency.pool(1) as pool:
            suggestion = pool.submit(suggest, query, ask, False, plan.given or True)
            _wait(suggestion)
    try:
        suggested: dict | None = suggestion.result().data
    except ModelUnavailable:
        suggested = None
    text = need_spec.query_for(query, spec_rules.merge(suggested, plan.given))
    text = need_spec.search_text(text).text  # also if no model read the exclusions
    with search_budget.with_model(text):  # the caller announced the need as it was typed
        return {**scan(text), "query": query}, suggestion


def _name_guess(
    query: str, suggested: dict, result: Result, resolve: Callable[[list, list], list[Candidate]]
) -> list[Candidate]:
    """Name guesses resolved in the catalogs or live on GitHub (`named.resolve`), with the stale
    catalog measures filled in (a repo that gave 404 drops out); without a catalog a
    `not_applicable` note."""
    try:
        # on a name clash, prefer the repo that overlaps the need and the model queries
        dictionary = remote_search.dictionary()
        groups = [
            group
            for text in (query, *suggested["queries"])
            for group in search_terms.term_groups(text, dictionary)
        ]
        found = {
            candidate["name"].lower(): candidate
            for candidate in resolve(suggested["names"], groups)
        }
    except NotApplicable as error:
        result["not_applicable"]["model-name"] = str(error)[:120]
        return []
    catalog.fill_from_catalog(found, not_found(result))
    return list(found.values())


def _queries(
    suggested: dict, scan: Callable[[str], Result], result: Result
) -> tuple[list[Result], named.Checked]:
    """The model's queries and, at the same time, the live check of its `owner/name` guesses."""
    with search_budget.sub_queries(suggested["queries"]), concurrency.pool(1) as pool:
        _, language = search_terms.parse_terms(result["query"], remote_search.dictionary())
        live = pool.submit(named.check, suggested["names"], language)
        extras = _sub_queries(suggested["queries"], scan, result["unavailable"])
        return extras, live.result()


def _prepare(provided: dict) -> Future[Answer]:
    """A suggestion taken earlier (family unknown, so not written to `models`)."""
    future: Future[Answer] = Future()
    future.set_result(Answer(provided, "", "", []))
    return future


def expand(
    query: str, scan: Callable[[str], Result], ask: Callable[[str], dict] | None = None,
    plan: ModelPlan | None = None,
) -> Result:  # fmt: skip
    """The model path: the original scan and the suggestion (or `plan.suggestion`) run together;
    the suggested queries go through `scan`, the names through the catalog, and the lists are
    fused with RRF. With the spec on (`need_spec.is_enabled` or `plan.given`) the suggestion comes
    first, then a scan without the exclusions (`_with_spec`). If the model is unavailable, the
    original list is returned and `result["model"]` says why. Sub-queries are light
    (`search_budget.sub_queries`); the caller enriches the fused list once."""
    plan = plan or ModelPlan()
    with_spec = plan.given is not None or need_spec.is_enabled(plan.deep)
    if with_spec:
        result, suggestion = _with_spec(query, scan, ask, plan)
    else:
        result, suggestion = _original_and_suggestion(query, scan, ask, plan.suggestion)
    try:
        answer = suggestion.result()
    except ModelUnavailable as error:
        return _failed(result, error, plan.given)
    suggested = answer.data
    if with_spec:
        suggested = need_spec.write(result, spec_rules.merge(suggested, plan.given), plan.given)
    if refused := need_spec.search_text(query).refused:
        clean = query_conditions.clean_queries(suggested["queries"], refused)
        suggested = {**suggested, "queries": clean}
    progress.progress(f"model: {len(suggested['queries'])} model queries running")
    if plan.on_query and suggested["queries"]:
        plan.on_query(suggested["queries"])
    extras, checked = _queries(suggested, scan, result)
    merge_notes(result, extras)  # merge first, so a sub-query's 404 also counts
    resolve = functools.partial(named.resolve, loose=with_spec, checked=checked)
    names = _name_guess(query, suggested, result, resolve)
    result["model_names"] = _unlisted(suggested["names"], checked)
    lists = [extra["candidates"] for extra in extras]
    result["candidates"] = ranking.fuse(result["candidates"], lists, names)
    drop_not_found(result)  # also repos that only a sub-query found missing
    if with_spec:  # the judge also judges the model's own name guesses
        result["name_guesses"] = _for_judge(suggested["names"], names, checked)
    _finish(result, extras, answer._replace(data=suggested), len(names))
    return result


def _unlisted(guesses: list[str], checked: named.Checked) -> list[str]:
    """The guesses for `name_guesses.unresolved`: not one that GitHub does not have, nor one
    that it admitted (it is a candidate, maybe under another name)."""
    done = {*checked.missing, *checked.admitted}
    return [name for name in guesses if name.lower() not in done]


def _for_judge(
    guesses: list[str], names: list[Candidate], checked: named.Checked
) -> dict[str, Any]:
    """What the judge's own name check needs: the guesses, the ones found, and the ones that the
    live check answered (not read again; the rest is read by REST only)."""
    found = [candidate["name"] for candidate in names]
    return {"given": guesses, "found": found, "checked": sorted(checked.settled())}


def _failed(result: Result, error: ModelUnavailable, given: spec_rules.Spec | None) -> Result:
    """The model path failed: the reason goes to the note and to `models` (turning it off is
    not a failure); the caller's spec still applies."""
    off, reason = isinstance(error, ModelOff), str(error)
    note_no_model(result, "off" if off else "failed", reason)
    if not off:
        routing.record(result, "suggestion", "-", [reason])
    if given is not None:
        need_spec.write(result, spec_rules.merge(None, given), given)
    return result


def _finish(result: Result, extras: list[Result], answer: Answer, found: int) -> None:
    """Neighbours of the sub-queries, the checked source, the model note with the answering
    family, and `models` (skipped for a suggestion taken earlier: family unknown). `answer.data`
    is the suggestion as it was used; `found` counts the name guesses that resolved."""
    suggested, note, family, failed = answer
    if family:
        routing.record(result, "suggestion", family, failed)
    family = family or "earlier answer"
    neighbors = [name for part in [result, *extras] for name in part.get("neighbors", [])]
    result["neighbors"] = list(dict.fromkeys(neighbors))
    result["sources_checked"].append("model")
    result["queries"] = suggested["queries"]
    result["model_state"] = ModelState("answered")
    result["model"] = (
        f"model ({family}): queries {'; '.join(suggested['queries']) or '-'}; tools it named: "
        f"{len(suggested['names'])}, found by name: {found}" + (f"; {note}" if note else "")
    )
