"""The judge: on in a deep search, together with the spec (`BUILTALREADY_JUDGE=1` also turns it on
in a quick search, `0` off).

For a result with a spec, the candidate pool (`judging.pool`) and its README intros are judged
against the conditions, in parallel calls of `CHUNK` candidates (`judge_calls`); the rules are in
`judging`, the verdict in `verdict`. The judge never learns who found a candidate. If it fails, the
order stays, there is no verdict, and the result is incomplete (`result.incomplete_reasons`).
"""

import functools
from datetime import UTC, datetime

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.core.failures import Side
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.judgment import (
    alternatives,
    evidence,
    judging,
    open_points,
    services,
    verdict,
)
from builtalready.core.need import spec_rules
from builtalready.core.result import Result, spec_of
from builtalready.core.texts.readme_text import readme_intro
from builtalready.infra import concurrency, errors, progress
from builtalready.llm import calls, judge_calls, relevance, routing, second_look
from builtalready.sources import enrich, extra_evidence, remote_search
from builtalready.sources.github import github_batch, live_names, search_budget
from builtalready.sources.registries import (
    container_images,
    package_claims,
    package_names,
    package_use,
)

CHUNK = 12  # candidates per call; chunks run together (46 candidates in one call took 58 s)
COMPOSE_MAX = 20  # tools whose compose files are read for an open exclusion
WEB_POOL = 12  # top web candidates always in the pool, even if low in the fused list


def _ask(
    result: Result,
    conditions: list[spec_rules.Condition],
    pool: list[tuple[int, Candidate]],
    ask: judge_calls.Asker | None,
) -> tuple[calls.Answer, str, str]:  # fmt: skip
    """The judge's answer, model and note; nobody is asked about an empty pool."""
    if not pool:
        return calls.Answer({"items": []}, "", "-", []), "-", ""
    prompts = [
        judging.build_prompt(
            spec_of(result), conditions, pool[start : start + CHUNK], result["query"]
        )
        for start in range(0, len(pool), CHUNK)
    ]
    return judge_calls.ask_judges(prompts, judge_calls.searchers(result), ask)


def evaluate(result: Result, ask: judge_calls.Asker | None = None, deep: bool = False) -> None:
    """Ask the judge about the candidates, label and reorder them; summary in
    `result["judge"]`. With `deep` (`--deep`) a second look follows (`second_look.run`)."""
    if reason := _why_not(result, ask):
        result["judge"] = {"verdict": None, "reason": reason}
        return
    conditions = _conditions(result)
    candidates, names_unreadable, names_tried = _pool(result)
    screened = relevance.screen(result, candidates) if deep else candidates
    pool = judging.numbered(screened)
    progress.progress(f"reading: READMEs of {len(screened)} candidates")
    unreadable = read_readmes(screened, conditions if deep else None)
    progress.progress(f"judging: {len(pool)} candidates")
    try:
        judge, model, family_note = _ask(result, conditions, pool, ask)
    except calls.ModelUnavailable as error:
        routing.record(result, "judge", "-", [str(error)])
        result["judge"] = {"verdict": None, "reason": f"judge unavailable: {error}"}
        return
    routing.record(result, "judge", judge.family, judge.failed)
    answer = verdict.Answer(judge.data, unreadable, names_unreadable, names_tried)
    judgment = verdict.judge_all(pool, conditions, judge.data, datetime.now(UTC).date())
    broken = verdict.coverage(result, len(judgment.labels), len(pool), answer)
    notes = [family_note] if family_note else []
    if len(screened) < len(candidates):
        notes.append(f"judged {len(screened)} of {len(candidates)} after the relevance check")
    if deep:
        progress.progress("second look: open conditions, with the full READMEs")
        judgment, note = _look_again(result, conditions, judgment, ask)
        notes.append(note)
        broken += ["second look"] if note.startswith(second_look.FAILED) else []
    today = datetime.now(UTC).date()
    result["judge"] = {
        **verdict.conclude(result, verdict.Context(pool, conditions, today), judgment, broken),
        "adapter": f"{judge.family}/{model}",
        "over_budget": search_budget.skipped_count(),
        "notes": notes,
    }
    _risk(result)


def _why_not(result: Result, ask: judge_calls.Asker | None) -> str:
    """Why there is nothing to ask, before pages of other sites are read for the judge."""
    if not result.get("spec"):
        return "no spec"
    return f"judge unavailable: {calls.ModelOff()}" if ask is None and calls.is_off() else ""


def _look_again(
    result: Result,
    conditions: list[spec_rules.Condition],
    judgment: verdict.Judgment,
    ask: judge_calls.Asker | None,
) -> tuple[verdict.Judgment, str]:
    """The second look of a deep search and the compose files. A tool that fits without having been
    read whole is marked, so that it cannot carry a "use" (`verdict.READ_IN_PART`)."""
    judgment, note = second_look.run(result, conditions, judgment, ask)
    for candidate in result["candidates"]:
        if judgment.labels.get(candidate["name"], ("",))[0] == "fit":
            candidate.setdefault("full_readme", False)
    _check_compose_files(result, conditions, judgment)
    return judgment, note


def _check_compose_files(
    result: Result, conditions: list[spec_rules.Condition], judgment: verdict.Judgment
) -> None:
    """The compose files of the first tools that do the job and leave an exclusion open: one that
    starts the excluded service is no longer proven to fit (`services.suspect`). A tool without
    such a file often has it as an example in its README (norish)."""
    labels, states = judgment
    doubtful = [
        candidate
        for candidate in result["candidates"]
        if labels.get(candidate["name"], ("",))[0] in ("fit", "job_proven")
        and services.open_exclusions(conditions, states[candidate["name"]])
    ][:COMPOSE_MAX]
    if not doubtful:
        return
    texts = container_images.repository_texts([candidate["name"] for candidate in doubtful])
    for candidate in doubtful:
        name = candidate["name"]
        _, files = texts.get(name, (None, []))
        if _is_library(candidate):
            files = []  # they start what its own tests need
        elif services.has_other_default(_readme(name)):
            continue  # healthchecks: SQLite, and an example file with PostgreSQL
        elif not files:
            files = container_images.linked_compose_files(name, _readme(name))
        proofs = services.suspect(conditions, states[name], files)
        if not proofs and not files:
            proofs = services.suspect(conditions, states[name], _compose_examples(name), "readme")
        if not proofs:
            continue
        candidate["evidence"] = [*candidate.get("evidence", []), *proofs]
        labels[name] = judging.label(conditions, states[name], candidate.get("disputed", ()))
        started = "; ".join(
            f"{proof['condition']}: {services.place(proof['source'])} starts it" for proof in proofs
        )
        candidate["judge"] = open_points.row_note(
            labels[name][0], conditions, states[name], started
        )


def _is_library(candidate: Candidate) -> bool:
    """Is it a package that code imports (rate-limiter-flexible)? Known by its registry; a service
    is seldom found as one."""
    systems = {candidate.get("ecosystem")} | {
        package["manager"] for package in candidate.get("packages") or []
    }
    return not systems.isdisjoint(REGISTRIES)


def _compose_examples(repo: str) -> list[str]:
    return services.compose_examples(_readme(repo))


def _readme(repo: str) -> str:
    try:
        return package_claims.readme_of(repo)
    except errors.ERRORS:
        return ""


def _conditions(result: Result) -> list[spec_rules.Condition]:
    """The job and the conditions of the spec, in the order in which they are numbered."""
    assumptions = result.get("assumptions") or []
    job_assumed = any(assumption["field"] == "job" for assumption in assumptions)
    job = judging.job_condition(spec_of(result), result["query"], job_assumed)
    return [job, *spec_rules.conditions(spec_of(result))]


def _pool(result: Result) -> tuple[list[Candidate], int, int]:
    """(pool, unreadable name guesses, guesses tried): the first candidates, the model's names, the
    best of the web search and the candidates of the extra channels."""
    names, unreadable, tried = name_guesses(result)
    web = (result.get("web") or {}).get("candidates", [])[:WEB_POOL]
    extras = [*result.get("hub_neighbors", []), *result.get("channel_pool", [])]
    wanted = [*names, *(candidate["name"] for candidate in web), *extras]
    return judging.pool(result["candidates"], wanted), unreadable, tried


def _risk(result: Result) -> None:
    """Add the leading candidate's risks outside the conditions (`verdict.risks`)."""
    if "judge" not in result:
        raise KeyError("judge")
    if details := result["judge"].get("details"):
        leading = next(
            candidate
            for candidate in result["candidates"]
            if candidate["name"] == details["candidate"]
        )
        try:
            package_names.add([leading], result["unavailable"])  # with its known vulnerabilities
            readme = second_look.full_readme(leading)
            package_use.count_dependencies(leading)  # "its package does not install it"
            details["risks"] = verdict.risks(leading, datetime.now(UTC).date(), readme)
        except errors.ERRORS as error:  # the verdict stands without them
            result["unavailable"][Side("judge", "risks")] = errors.reason_of(error)[:120]


def name_guesses(result: Result) -> tuple[list[str], int, int]:
    """(name guesses for the pool, unreadable count, tried on GitHub but not added). The guesses
    found in the catalogs or live, plus `owner/name` guesses outside them that GitHub has and
    the gate admits (`live_names`, the same check as the quick search; batched, else by REST;
    added with source "model"; a guess that the first check answered is not read again). A 404 is
    made up and a refused one is not a tool for the pool: neither is a gap; only unreadable ones
    count. Verified guesses count once in the coverage denominator, in the pool."""
    guess = result.get("name_guesses") or {}
    found = list(guess.get("found", []))
    seen = {item.lower() for item in found} | {
        str(item["name"]).lower() for item in result["candidates"]
    }
    seen_live = {str(item).lower() for item in guess.get("checked", [])}  # answered already
    outside = [
        item
        for item in guess.get("given", [])
        if is_repo(item) and item.lower() not in seen | seen_live
    ]
    if not outside:
        return found, 0, 0
    # after the first check (`checked` given) what it could not read goes straight to REST
    checked = live_names.check(outside, rest=True, batch="checked" not in guess)
    admitted = {  # two names of one moved repository lead to it once
        candidate["name"].lower(): candidate
        for item in outside
        if (candidate := checked.admitted.get(item.lower())) is not None
    }
    _add_admitted(result, list(admitted.values()), found, seen)
    unread = sum(item.lower() not in checked.settled() for item in outside)
    return found, unread, len(outside) - len(admitted)


def _add_admitted(
    result: Result, admitted: list[Candidate], found: list[str], seen: set[str]
) -> None:
    """Put the guesses that passed the live check into the candidates (`seen`: the lower-case
    names that are there already) and into `found`."""
    for candidate in admitted:
        name = candidate["name"].lower()
        # an old name: the repo is listed under its new one
        if name not in seen:
            seen.add(name)
            result["candidates"].append({**candidate, "sources": ["model"]})
        if name not in {item.lower() for item in found}:
            found.append(candidate["name"])


def read_readmes(
    candidates: list[Candidate], deep_conditions: list[spec_rules.Condition] | None = None
) -> int:
    """Read the README intro (`judge_readme`, at most `judging.README_MAX` characters) and the
    README's own limitation sentences (`judging.limitations`) of the pool's repos, concurrently.
    In a deep search the paragraphs that name the words of a condition come too: "not proven" about
    a thing that the README states further down sent the reader away from a good tool.
    Short READMEs get extra evidence (`extra_evidence`; also the home page in a deep search).
    A missing README (404) is not a gap; return the count of other errors (for coverage)."""
    missing = [
        candidate
        for candidate in candidates
        if is_repo(candidate["name"]) and not candidate.get("judge_readme")
    ]
    github_batch.prefetch_readmes([candidate["name"] for candidate in missing])
    reads = [
        functools.partial(remote_search.read_github, f"repos/{candidate['name']}/readme", raw=True)
        for candidate in missing
    ]
    conditions = deep_conditions or []
    terms = {word for entry in conditions for word in evidence.meaningful(entry["text"])}
    unreadable = 0
    futures = concurrency.run_concurrently(reads, "reading")
    for candidate, future in zip(missing, futures, strict=True):
        try:
            text = future.result()
            candidate["ways_without"] = alternatives.ways_without(text)
            intro, limit = readme_intro(text, judging.README_MAX), judging.limitations(text)
            if terms:
                most, start = judging.CONDITIONS_README, judging.README_MAX
                intro = judging.focused_text(text, terms, most, start) or intro
                candidate["readme_max"] = most
            candidate["judge_readme"] = (
                f"{intro} {limit}" if limit and limit not in intro else intro
            )
        except errors.ERRORS as error:
            unreadable += not enrich.is_not_found(error)
    extra_evidence.add(candidates, page=deep_conditions is not None)
    return unreadable
