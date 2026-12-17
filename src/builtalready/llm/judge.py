"""The judge: on in a deep search, together with the spec (`BUILTALREADY_JUDGE=1` also turns it on
in a quick search, `0` off).

For a result with a spec, the candidate pool (`judging.pool`) and its README intros are judged in
one model call against the conditions; the rules are in `judging`, the verdict in `verdict`. The
family is `BUILTALREADY_JUDGE_FAMILY=codex|claude` (only that one), otherwise the opposite of the
searcher (`routing.in_order`: the web family, else the suggestion family). If both searched, or the
opposite family fails, the remaining one judges and the note says so. The judge never learns who
found a candidate. Claude runs without tools in an empty temp dir, model `BUILTALREADY_JUDGE_MODEL`
(default sonnet), time box `TIMEOUT` s. If the judge fails, the order stays, there is no verdict and
the reason is written; completeness and exit code do not change.
"""

import contextlib
import functools
import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from builtalready.core import evidence, judging, spec_rules, verdict
from builtalready.core.parsing import is_repo, readme_intro
from builtalready.infra import concurrency, errors
from builtalready.llm import calls, routing
from builtalready.sources import enrich, extra_evidence, remote_search, search_budget, web_verify

VERSION, TIMEOUT, SECOND_TIMEOUT = "2", 90, 120
OPEN = {"unknown", evidence.SUSPECT}  # states asked again in the second look
CHUNK = 12  # candidates per call; chunks run together (46 candidates in one call took 58 s)
ADAPTER, MODEL = "BUILTALREADY_JUDGE_FAMILY", "BUILTALREADY_JUDGE_MODEL"
Asker = Callable[[str], dict]
OPPOSITE = routing.OPPOSITE
SEARCHER = "codex"  # first family of the suggestion step (the searcher if unknown)
SECOND_CANDIDATES, SECOND_CHUNK = 10, 5  # second look: most candidates; candidates per call
FIT_AUDIT = 3  # this many "fit" candidates are checked again with the full README
SECOND_LABELS = ("fit", "job_proven", "partial", "unknown")  # eliminated ones are not asked
WEB_POOL = 12  # top web candidates always in the pool, even if low in the fused list


def adapter(searcher: Iterable[str] = ()) -> tuple[tuple[str, ...], str]:
    """(families in order, Claude model). `BUILTALREADY_JUDGE_FAMILY` (codex | claude) means only
    that one; otherwise `routing.in_order("judge", searcher)`: the searcher's opposite first,
    then the other. No searcher means `SEARCHER`. Model: `BUILTALREADY_JUDGE_MODEL` or sonnet."""
    choice = os.environ.get(ADAPTER)
    families = (
        (choice,) if choice in OPPOSITE else routing.in_order("judge", set(searcher) or {SEARCHER})
    )
    return families, os.environ.get(MODEL) or "sonnet"


def searchers(result: dict[str, Any]) -> set[str]:
    """The searching families: those that answered the web search, else the suggestion
    family (`SEARCHER` if unknown)."""
    if web := (result.get("web") or {}).get("family"):
        return set(web.split("+"))
    suggestion = (result.get("models") or {}).get("suggestion")
    return {suggestion if suggestion in OPPOSITE else SEARCHER}


def _model(family_: str, model: str) -> str:
    return model if family_ == "claude" else "-"


def _ask_judges(
    prompts: list[str], searcher: set[str], ask: Asker | None, seconds: float | None = None
) -> tuple[calls.Answer, str, str]:
    """The judge's answer, model and note. Chunks run together, each through
    `calls.ask_family` (a given `ask` replaces only the first family). Candidates of a failed
    chunk stay unjudged (`verdict.coverage` sees it); if all fail, `ModelUnavailable`."""
    families, model = adapter(searcher)

    def chunk(prompt: str) -> calls.Answer:
        return calls.ask_family(
            families[:1] if ask else families,
            lambda a: _question(prompt, a, _model(a, model)),
            lambda a: ask or asker(a, _model(a, model), seconds),
        )

    answers, failed = [], []
    for future in concurrency.run_concurrently([functools.partial(chunk, i) for i in prompts]):
        try:
            answers.append(future.result())
        except calls.ModelUnavailable as error:
            failed.append(str(error))
    if not answers:
        raise calls.ModelUnavailable("; ".join(dict.fromkeys(failed)))
    family_ = answers[0].family
    same = searcher & {c.family for c in answers}
    remark = f"searcher and judge are the same family ({', '.join(sorted(same))})" if same else ""
    failed += [n for c in answers for n in c.failed]
    data = {"items": [item for c in answers for item in c.data["items"]]}
    return (
        calls.Answer(data, "", family_, list(dict.fromkeys(failed))),
        _model(family_, model),
        remark,
    )


def evaluate(result: dict[str, Any], ask: Asker | None = None, deep: bool = False) -> None:
    """Ask the judge about the candidates, label and reorder them; summary in
    `result["judge"]`. With `deep` (`--deep`) a second look follows (`second_look`)."""
    if not result.get("spec"):
        result["judge"] = {"verdict": None, "reason": "no spec"}
        return
    job_assumed = any(v["field"] == "job" for v in result.get("assumptions") or [])
    condition = [judging.job_condition(result["spec"], result["query"], job_assumed)]
    condition += spec_rules.conditions(result["spec"])
    web = result.get("web") or {}
    names, names_unreadable, names_tried = name_guesses(result)
    web_names = [w["name"] for w in web.get("candidates", [])[:WEB_POOL]]
    extras = [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    pool = judging.pool(result["candidates"], [*names, *web_names, *extras])
    unreadable = read_readmes([a for _, a in pool], deep)
    prompts = [
        judging.build_prompt(result["spec"], condition, pool[b : b + CHUNK], result["query"])
        for b in range(0, len(pool), CHUNK)
    ]
    try:
        judge, model, remark = _ask_judges(prompts, searchers(result), ask)
    except calls.ModelUnavailable as error:
        routing.record(result, "judge", "-", [str(error)])
        result["judge"] = {"verdict": None, "reason": f"judge unavailable: {error}"}
        return
    routing.record(result, "judge", judge.family, judge.failed)
    data, family_ = judge.data, judge.family
    answer = verdict.Answer(data, unreadable, names_unreadable, names_tried)
    judgment = verdict.judge_all(pool, condition, data)
    broken = verdict.coverage(result, len(judgment[0]), len(pool), answer)
    notes = [remark] if remark else []
    if deep:
        judgment, note = second_look(result, condition, judgment, ask)
        notes.append(note)
    result["judge"] = verdict.conclude(result, (pool, condition), judgment, broken)
    result["judge"] |= {
        "adapter": f"{family_}/{model}",
        "over_budget": search_budget.skipped_count(),
        "notes": notes,
    }
    _risk(result)


def _risk(result: dict[str, Any]) -> None:
    """Add the leading candidate's risks outside the conditions (`verdict.risks`)."""
    if details := result["judge"].get("details"):
        leading = next(a for a in result["candidates"] if a["name"] == details["candidate"])
        if "advisories" not in leading:  # not among the first that deps.dev was asked about
            with contextlib.suppress(*errors.ERRORS):
                leading["advisories"] = enrich.advisories(leading)
        details["risks"] = verdict.risks(leading, datetime.now(UTC).date(), _full_readme(leading))


def _question(prompt: str, family: str, model: str) -> calls.Question:
    return calls.Question(f"judge{VERSION}\n{family}\n{model}\n{prompt}", prompt, "judge")


def second_look(
    result: dict[str, Any],
    condition: list[spec_rules.Condition],
    judgment: verdict.Judgment,
    ask: Asker | None = None,
) -> tuple[verdict.Judgment, str]:
    """Second look (`--deep` only). The first `FIT_AUDIT` "fit" candidates and the leading
    candidates (order before the judge, at most `SECOND_CANDIDATES`) whose job or stated
    condition is unknown are asked again with the full README (`judging.focused_readme`, at most
    `judging.FULL_README` characters), so a known tool with a short README start is not left
    behind and a violation at the end of a README is seen. Calls of `SECOND_CHUNK` run together
    (time box `SECOND_TIMEOUT`); states merge in `_second_state`. Unanswered candidates keep the
    first judgment. Returns (judgment, note)."""
    labels, states = judgment
    selected, asked = _second_selection(result["candidates"], condition, judgment)
    if not asked:
        return judgment, "second look: no candidate to verify"
    lower = [condition[i - 1] for i in asked]
    term = {s for k in lower for s in k["text"].casefold().split() if len(s) > 3}
    full = [
        a | {"judge_readme": _focused_intro(a, term), "readme_max": judging.FULL_README}
        for a in selected
    ]
    pool = judging.pool(full)
    prompts = [
        judging.build_prompt(result["spec"], lower, pool[b : b + SECOND_CHUNK], result["query"])
        for b in range(0, len(pool), SECOND_CHUNK)
    ]
    try:
        answer, _, _ = _ask_judges(prompts, searchers(result), ask, SECOND_TIMEOUT)
    except calls.ModelUnavailable as error:
        return judgment, f"second look failed ({error}); the first verdict stands"
    identity = dict(pool)
    items = [(identity[o["id"]], o) for o in answer.data["items"] if o["id"] in identity]
    proven = 0
    for a, item in items:
        for j, s in judging.proven(a, lower, item["checks"]).items():
            new = _second_state(states[a["name"]][asked[j - 1]], s, asked[j - 1])
            proven += new == s != states[a["name"]][asked[j - 1]]
            states[a["name"]][asked[j - 1]] = new
        labels[a["name"]] = judging.label(condition, states[a["name"]])
        original = next(x for x in selected if x["name"] == a["name"])  # update the table note
        original["judge"] = f"{labels[a['name']][0]}: {' '.join(item['why'].split())[:100]}"
        original["full_readme"] = True
    remark = f"second look: {len(full)} candidates, {proven} conditions proven"
    missing = len(full) - len(items)
    return (labels, states), remark + (f"; unanswered {missing}" if missing else "")


def _focused_intro(a: dict[str, Any], term: set[str]) -> str:
    """The full README cut to its start and the paragraphs that name a condition term."""
    return readme_intro(judging.focused_readme(_full_readme(a), term), judging.FULL_README)


def _second_selection(
    candidates: list[dict[str, Any]],
    condition: list[spec_rules.Condition],
    judgment: verdict.Judgment,
) -> tuple[list[dict[str, Any]], list[int]]:
    """(candidates for the second look, condition numbers to ask): the first `FIT_AUDIT` "fit"
    candidates with all conditions (no "use" without reading the whole README), then leading
    candidates with an open condition; at most `SECOND_CANDIDATES`."""
    labels, states = judgment
    to_ask = [
        1,
        *judging.stated_requirements(condition),
        *judging.stated_exclusions(condition),
    ]  # 1: the job itself
    in_order = [a for a in candidates if labels.get(a["name"], ("",))[0] in SECOND_LABELS]
    fits = [a for a in in_order if labels[a["name"]][0] == "fit"][:FIT_AUDIT]
    is_open = {a["name"]: {i for i in to_ask if states[a["name"]][i] in OPEN} for a in in_order}
    is_open |= {a["name"]: set(to_ask) for a in fits}
    selected = [*fits, *(a for a in in_order if is_open[a["name"]] and a not in fits)][
        :SECOND_CANDIDATES
    ]
    return selected, sorted(set().union(*(is_open[a["name"]] for a in selected)))


def _second_state(first: str, new: str, condition_no: int) -> str:
    """The condition's state after the second look: an open state takes the new evidence. A
    proven condition (not the job) that the rest of the README violates becomes `CONFLICT` (a
    "laws are out of scope" note at the end once let a tool get "use"); other evidence stays."""
    if first in OPEN:
        return first if new in OPEN else new
    return evidence.CONFLICT if (first, new) == ("met", "violated") and condition_no > 1 else first


def _full_readme(a: dict[str, Any]) -> str:
    """The candidate's full README (read once per run); the first-look intro if unreadable."""
    try:
        return remote_search.read_github(f"repos/{a['name']}/readme", raw=True)
    except errors.ERRORS:
        return str(a.get("judge_readme") or "")


def name_guesses(result: dict[str, Any]) -> tuple[list[str], int, int]:
    """(name guesses for the pool, unreadable count, tried with `repos/` but not added). The
    guesses found in the catalog, plus `owner/name` guesses outside it that exist on GitHub
    (`web_verify`; added with source "model"). A 404 is made up, not a gap; only unreadable
    ones count. Verified guesses count once in the coverage denominator, in the pool."""
    guess = result.get("name_guesses") or {}
    found = list(guess.get("found", []))
    seen = {a.lower() for a in found} | {str(a["name"]).lower() for a in result["candidates"]}
    outside = [a for a in guess.get("given", []) if is_repo(a) and a.lower() not in seen]
    if not outside:
        return found, 0, 0
    web_candidate = [{"name": a, "record": "github", "urls": [], "reason": ""} for a in outside]
    correct, counter = web_verify.verify(web_candidate)
    for w in correct:
        if w["name"].lower() not in seen:  # an old name: the repo is listed under its new one
            result["candidates"].append(w["candidate"] | {"sources": ["model"]})
        found.append(w["name"])
    return found, counter["unreadable"], len(outside) - len(correct)


def read_readmes(candidates: list[dict[str, Any]], deep: bool = False) -> int:
    """Read the README intro (`judge_readme`, at most `judging.README_MAX` characters) and the
    README's own limitation sentences (`judging.limitations`) of the pool's repos, concurrently.
    Short READMEs get extra evidence (`extra_evidence`; also the home page in a deep search).
    A missing README (404) is not a gap; return the count of other errors (for coverage)."""
    missing = [a for a in candidates if is_repo(a["name"]) and not a.get("judge_readme")]
    read = [
        functools.partial(remote_search.read_github, f"repos/{a['name']}/readme", raw=True)
        for a in missing
    ]
    error = 0
    for a, answer in zip(missing, concurrency.run_concurrently(read), strict=True):
        try:
            text = answer.result()
            intro, limit = readme_intro(text, judging.README_MAX), judging.limitations(text)
            a["judge_readme"] = f"{intro} {limit}" if limit and limit not in intro else intro
        except errors.ERRORS as h:
            error += not enrich.is_not_found(h)
    extra_evidence.add(candidates, page=deep)
    return error


def asker(family_: str, model: str, seconds: float | None = None) -> Asker:
    """The family's one-question function for the `judge` schema (`calls.asker`); time box
    `seconds`, else `TIMEOUT` (the second look uses `SECOND_TIMEOUT`)."""
    return calls.asker(family_, "judge", seconds or TIMEOUT, model)
