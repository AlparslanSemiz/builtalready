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


def _model(family: str, model: str) -> str:
    return model if family == "claude" else "-"


def _ask_judges(
    prompts: list[str], searcher: set[str], ask: Asker | None, seconds: float | None = None
) -> tuple[calls.Answer, str, str]:
    """The judge's answer, model and note. Chunks run together, each through
    `calls.ask_family` (a given `ask` replaces only the first family). Candidates of a chunk
    that failed for good stay unjudged (`verdict.coverage` sees it); if all fail,
    `ModelUnavailable`."""
    families, model = adapter(searcher)

    def chunk(prompt: str) -> calls.Answer:
        return calls.ask_family(
            families[:1] if ask else families,
            lambda family: _question(prompt, family, _model(family, model)),
            lambda family: ask or asker(family, _model(family, model), seconds),
        )

    answers, failed = _ask_twice(prompts, chunk)
    if not answers:
        raise calls.ModelUnavailable("; ".join(dict.fromkeys(failed)))
    first_family = answers[0].family
    same = searcher & {answer.family for answer in answers}
    family_note = (
        f"searcher and judge are the same family ({', '.join(sorted(same))})" if same else ""
    )
    failed += [note for answer in answers for note in answer.failed]
    data = {"items": [item for answer in answers for item in answer.data["items"]]}
    return (
        calls.Answer(data, "", first_family, list(dict.fromkeys(failed))),
        _model(first_family, model),
        family_note,
    )


def _ask_twice(
    prompts: list[str], chunk: Callable[[str], calls.Answer]
) -> tuple[list[calls.Answer], list[str]]:
    """The answers and the failure notes of all chunks, asked together. If some answered and some
    failed, the failure usually passes (an overloaded server): those are asked once more, except
    after a used-up time box."""
    answers: list[calls.Answer] = []
    failed: list[str] = []
    for _ in range(2):
        futures = concurrency.run_concurrently([functools.partial(chunk, text) for text in prompts])
        again = []
        for text, future in zip(prompts, futures, strict=True):
            try:
                answers.append(future.result())
            except calls.ModelUnavailable as error:
                failed.append(str(error))
                again += [text] * ("time box" not in str(error))
        prompts = again
        if not answers or not prompts:
            break
    return answers, failed


def evaluate(result: dict[str, Any], ask: Asker | None = None, deep: bool = False) -> None:
    """Ask the judge about the candidates, label and reorder them; summary in
    `result["judge"]`. With `deep` (`--deep`) a second look follows (`second_look`)."""
    if not result.get("spec"):
        result["judge"] = {"verdict": None, "reason": "no spec"}
        return
    job_assumed = any(
        assumption["field"] == "job" for assumption in result.get("assumptions") or []
    )
    conditions = [judging.job_condition(result["spec"], result["query"], job_assumed)]
    conditions += spec_rules.conditions(result["spec"])
    web = result.get("web") or {}
    names, names_unreadable, names_tried = name_guesses(result)
    web_names = [web_candidate["name"] for web_candidate in web.get("candidates", [])[:WEB_POOL]]
    extras = [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    pool = judging.pool(result["candidates"], [*names, *web_names, *extras])
    unreadable = read_readmes([candidate for _, candidate in pool], deep)
    prompts = [
        judging.build_prompt(
            result["spec"], conditions, pool[start : start + CHUNK], result["query"]
        )
        for start in range(0, len(pool), CHUNK)
    ]
    try:
        judge, model, family_note = _ask_judges(prompts, searchers(result), ask)
    except calls.ModelUnavailable as error:
        routing.record(result, "judge", "-", [str(error)])
        result["judge"] = {"verdict": None, "reason": f"judge unavailable: {error}"}
        return
    routing.record(result, "judge", judge.family, judge.failed)
    data, family = judge.data, judge.family
    answer = verdict.Answer(data, unreadable, names_unreadable, names_tried)
    judgment = verdict.judge_all(pool, conditions, data)
    broken = verdict.coverage(result, len(judgment[0]), len(pool), answer)
    notes = [family_note] if family_note else []
    if deep:
        judgment, note = second_look(result, conditions, judgment, ask)
        notes.append(note)
    result["judge"] = verdict.conclude(result, (pool, conditions), judgment, broken)
    result["judge"] |= {
        "adapter": f"{family}/{model}",
        "over_budget": search_budget.skipped_count(),
        "notes": notes,
    }
    _risk(result)


def _risk(result: dict[str, Any]) -> None:
    """Add the leading candidate's risks outside the conditions (`verdict.risks`)."""
    if details := result["judge"].get("details"):
        leading = next(
            candidate
            for candidate in result["candidates"]
            if candidate["name"] == details["candidate"]
        )
        if "advisories" not in leading:  # not among the first that deps.dev was asked about
            with contextlib.suppress(*errors.ERRORS):
                leading["advisories"] = enrich.advisories(leading)
        details["risks"] = verdict.risks(leading, datetime.now(UTC).date(), _full_readme(leading))


def _question(prompt: str, family: str, model: str) -> calls.Question:
    return calls.Question(f"judge{VERSION}\n{family}\n{model}\n{prompt}", prompt, "judge")


def second_look(
    result: dict[str, Any],
    conditions: list[spec_rules.Condition],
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
    selected, asked = _second_selection(result["candidates"], conditions, judgment)
    if not asked:
        return judgment, "second look: no candidate to verify"
    asked_conditions = [conditions[i - 1] for i in asked]
    terms = {
        text
        for condition in asked_conditions
        for text in condition["text"].casefold().split()
        if len(text) > 3
    }
    full = [
        candidate
        | {"judge_readme": _focused_intro(candidate, terms), "readme_max": judging.FULL_README}
        for candidate in selected
    ]
    pool = judging.pool(full)
    prompts = [
        judging.build_prompt(
            result["spec"], asked_conditions, pool[start : start + SECOND_CHUNK], result["query"]
        )
        for start in range(0, len(pool), SECOND_CHUNK)
    ]
    try:
        answer, _, _ = _ask_judges(prompts, searchers(result), ask, SECOND_TIMEOUT)
    except calls.ModelUnavailable as error:
        return judgment, f"second look failed ({error}); the first verdict stands"
    by_id = dict(pool)
    items = [(by_id[entry["id"]], entry) for entry in answer.data["items"] if entry["id"] in by_id]
    proven = 0
    for candidate, item in items:
        for number, text in judging.proven(candidate, asked_conditions, item["checks"]).items():
            new = _second_state(
                states[candidate["name"]][asked[number - 1]], text, asked[number - 1]
            )
            proven += new == text != states[candidate["name"]][asked[number - 1]]
            states[candidate["name"]][asked[number - 1]] = new
        labels[candidate["name"]] = judging.label(conditions, states[candidate["name"]])
        # update the table note
        original = next(chosen for chosen in selected if chosen["name"] == candidate["name"])
        original["judge"] = f"{labels[candidate['name']][0]}: {' '.join(item['why'].split())[:100]}"
        original["full_readme"] = True
    summary = f"second look: {len(full)} candidates, {proven} conditions proven"
    missing = len(full) - len(items)
    return (labels, states), summary + (f"; unanswered {missing}" if missing else "")


def _focused_intro(candidate: dict[str, Any], terms: set[str]) -> str:
    """The full README cut to its start and the paragraphs that name a condition term."""
    return readme_intro(judging.focused_readme(_full_readme(candidate), terms), judging.FULL_README)


def _second_selection(
    candidates: list[dict[str, Any]],
    conditions: list[spec_rules.Condition],
    judgment: verdict.Judgment,
) -> tuple[list[dict[str, Any]], list[int]]:
    """(candidates for the second look, condition numbers to ask): the first `FIT_AUDIT` "fit"
    candidates with all conditions (no "use" without reading the whole README), then leading
    candidates with an open condition; at most `SECOND_CANDIDATES`."""
    labels, states = judgment
    to_ask = [
        1,
        *judging.stated_requirements(conditions),
        *judging.stated_exclusions(conditions),
    ]  # 1: the job itself
    in_order = [
        candidate
        for candidate in candidates
        if labels.get(candidate["name"], ("",))[0] in SECOND_LABELS
    ]
    fits = [candidate for candidate in in_order if labels[candidate["name"]][0] == "fit"][
        :FIT_AUDIT
    ]
    open_by_name = {
        candidate["name"]: {i for i in to_ask if states[candidate["name"]][i] in OPEN}
        for candidate in in_order
    }
    open_by_name |= {candidate["name"]: set(to_ask) for candidate in fits}
    selected = [
        *fits,
        *(
            candidate
            for candidate in in_order
            if open_by_name[candidate["name"]] and candidate not in fits
        ),
    ][:SECOND_CANDIDATES]
    return selected, sorted(
        set().union(*(open_by_name[candidate["name"]] for candidate in selected))
    )


def _second_state(first: str, new: str, condition_no: int) -> str:
    """The condition's state after the second look: an open state takes the new evidence. A
    proven condition (not the job) that the rest of the README violates becomes `CONFLICT` (a
    "laws are out of scope" note at the end once let a tool get "use"); other evidence stays."""
    if first in OPEN:
        return first if new in OPEN else new
    return evidence.CONFLICT if (first, new) == ("met", "violated") and condition_no > 1 else first


def _full_readme(candidate: dict[str, Any]) -> str:
    """The candidate's full README (read once per run); the first-look intro if unreadable."""
    try:
        return remote_search.read_github(f"repos/{candidate['name']}/readme", raw=True)
    except errors.ERRORS:
        return str(candidate.get("judge_readme") or "")


def name_guesses(result: dict[str, Any]) -> tuple[list[str], int, int]:
    """(name guesses for the pool, unreadable count, tried with `repos/` but not added). The
    guesses found in the catalog, plus `owner/name` guesses outside it that exist on GitHub
    (`web_verify`; added with source "model"). A 404 is made up, not a gap; only unreadable
    ones count. Verified guesses count once in the coverage denominator, in the pool."""
    guess = result.get("name_guesses") or {}
    found = list(guess.get("found", []))
    seen = {item.lower() for item in found} | {
        str(item["name"]).lower() for item in result["candidates"]
    }
    outside = [
        item for item in guess.get("given", []) if is_repo(item) and item.lower() not in seen
    ]
    if not outside:
        return found, 0, 0
    guessed = [{"name": item, "record": "github", "urls": [], "reason": ""} for item in outside]
    verified, counts = web_verify.verify(guessed)
    for entry in verified:
        if entry["name"].lower() not in seen:  # an old name: the repo is listed under its new one
            result["candidates"].append(entry["candidate"] | {"sources": ["model"]})
        found.append(entry["name"])
    return found, counts["unreadable"], len(outside) - len(verified)


def read_readmes(candidates: list[dict[str, Any]], deep: bool = False) -> int:
    """Read the README intro (`judge_readme`, at most `judging.README_MAX` characters) and the
    README's own limitation sentences (`judging.limitations`) of the pool's repos, concurrently.
    Short READMEs get extra evidence (`extra_evidence`; also the home page in a deep search).
    A missing README (404) is not a gap; return the count of other errors (for coverage)."""
    missing = [
        candidate
        for candidate in candidates
        if is_repo(candidate["name"]) and not candidate.get("judge_readme")
    ]
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}/readme", raw=True)
        for candidate in missing
    ]
    unreadable = 0
    for candidate, future in zip(missing, concurrency.run_concurrently(reads), strict=True):
        try:
            text = future.result()
            intro, limit = readme_intro(text, judging.README_MAX), judging.limitations(text)
            candidate["judge_readme"] = (
                f"{intro} {limit}" if limit and limit not in intro else intro
            )
        except errors.ERRORS as error:
            unreadable += not enrich.is_not_found(error)
    extra_evidence.add(candidates, page=deep)
    return unreadable


def asker(family: str, model: str, seconds: float | None = None) -> Asker:
    """The family's one-question function for the `judge` schema (`calls.asker`); time box
    `seconds`, else `TIMEOUT` (the second look uses `SECOND_TIMEOUT`)."""
    return calls.asker(family, "judge", seconds or TIMEOUT, model)
