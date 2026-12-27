"""The judge's second look (deep search only): the leading candidates with their full README and
the first page of their documentation.

A known tool whose README starts short or leaves the features to its documentation is not left
behind, and a violation at the end of a README is seen before a candidate gets "use"."""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any, NamedTuple

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.judgment import disputes, evidence, judging, open_points, proof, verdict
from builtalready.core.need import spec_rules
from builtalready.core.output_types import Label
from builtalready.core.result import Result, spec_of
from builtalready.core.wording import cut
from builtalready.infra import errors
from builtalready.llm import calls, judge_calls
from builtalready.sources import documentation_search, extra_evidence, remote_search

TIMEOUT = 120  # time box (s)
FAILED = "second look failed"
OPEN: set[evidence.State] = {"unknown", evidence.SUSPECT}  # states asked again
CANDIDATES = 10  # at most
CHUNK = 5  # candidates per call
FIT_AUDIT = 3  # this many "fit" candidates are checked again with the full README
# eliminated ones are not asked
LABELS: tuple[Label, ...] = ("fit", "job_proven", "partial", "unknown")


class Asked(NamedTuple):
    """The conditions that the second look asks about: their numbers in the first look and the
    conditions themselves (the judge numbers them again from 1); `every` holds all conditions of
    the first look."""

    numbers: list[int]
    conditions: list[spec_rules.Condition]
    every: list[spec_rules.Condition]


def run(
    result: Result,
    conditions: list[spec_rules.Condition],
    judgment: verdict.Judgment,
    ask: judge_calls.Asker | None = None,
) -> tuple[verdict.Judgment, str]:
    """Second look (`--deep` only). The first `FIT_AUDIT` "fit" candidates and the leading
    candidates (well-used ones first, then the order before the judge, at most `CANDIDATES`) whose
    job or stated condition is unknown are asked again with the full README
    (`judging.focused_text`, at most `judging.FULL_README` characters) and the first page of the
    documentation. Calls of `CHUNK` run together
    (time box `TIMEOUT`); states merge in `_merged_state`. Unanswered candidates keep the
    first judgment. Returns (judgment, note)."""
    selected, numbers = _selection(result["candidates"], conditions, judgment)
    if not numbers:
        return judgment, "second look: no candidate to verify"
    asked = Asked(numbers, [conditions[number - 1] for number in numbers], conditions)
    full = _with_full_text(selected, asked.conditions)
    pool = judging.numbered(full)
    prompts = [
        judging.build_prompt(
            spec_of(result), asked.conditions, pool[start : start + CHUNK], result["query"]
        )
        for start in range(0, len(pool), CHUNK)
    ]
    try:
        answer, _, _ = judge_calls.ask_judges(prompts, judge_calls.searchers(result), ask, TIMEOUT)
    except calls.ModelUnavailable as error:
        return judgment, f"{FAILED} ({error}); the first labels stand"
    by_id = dict(pool)
    answered = {entry["id"]: entry for entry in reversed(answer.data["items"])}  # the first counts
    items = [(candidate, answered[i]) for i, candidate in by_id.items() if i in answered]
    settled = 0
    for candidate, item in items:
        original = next(chosen for chosen in selected if chosen["name"] == candidate["name"])
        settled += _take_answer(original, (candidate, item), asked, judgment)
    summary = f"second look: {len(full)} candidates, {settled} conditions settled"
    missing = len(full) - len(items)
    return judgment, summary + (f"; unanswered {missing}" if missing else "")


def _with_full_text(
    selected: list[Candidate], asked: list[spec_rules.Condition]
) -> list[Candidate]:
    """Copies of the candidates with what the judge reads this time: the parts of the full README
    and of the documentation around the words of the asked conditions."""
    terms = {word for condition in asked for word in evidence.meaningful(condition["text"])}
    read = {candidate["name"]: _read_readme(candidate) for candidate in selected}
    readmes = {row["name"]: read[row["name"]] or _intro(row) for row in selected}
    docs = extra_evidence.documentation(selected, readmes)
    musts = [condition["text"] for condition in asked if condition["kind"] == "must"]
    documentation_search.add(docs, readmes, musts)
    return [
        {
            **candidate,
            "docs": judging.focused_text(
                docs.get(candidate["name"], ""), terms, judging.DOCS_MAX, judging.DOCS_HEAD
            ),
            "judge_readme": judging.focused_text(readmes[candidate["name"]], terms),
            "readme_max": judging.FULL_README,
            "full_readme": read[candidate["name"]] is not None,
        }
        for candidate in selected
    ]


def _take_answer(
    original: Candidate,
    read: tuple[Candidate, dict[str, Any]],
    asked: Asked,
    judgment: verdict.Judgment,
) -> int:
    """Write one answer of the judge into the judgment and into the candidate's row (`original`;
    `read` is the copy the judge read and its answer). Returns how many conditions the look
    proved."""
    candidate, item = read
    labels, states = judgment
    name = candidate["name"]
    mine = states[name]
    fresh, proven = _merge(candidate, item["checks"], asked, mine)
    disputed = proof.disputed(
        candidate,
        asked.conditions,
        item["checks"],
        {i: mine[number] for i, number in enumerate(asked.numbers, 1)},
    )
    original["disputed"] = sorted(
        _still_disputed(original.get("disputed", ()), asked.numbers, fresh, mine)
        | {asked.numbers[i - 1] for i in disputed}
    )
    labels[name] = judging.label(asked.every, mine, original["disputed"])
    original["own_code"] = proof.own_code(candidate, asked.conditions, item["checks"], fresh)
    why = cut(item["why"], verdict.WHY_MAX)
    original["judge"] = open_points.row_note(labels[name][0], asked.every, mine, why)
    original["full_readme"] = candidate.get("full_readme", False)
    # what was read, for `verdict.conclude`
    original["judge_readme"] = candidate.get("judge_readme", "")
    original["readme_max"] = candidate.get("readme_max", judging.README_MAX)
    original["docs"] = candidate.get("docs", "")
    original["evidence"] = proof.merge(
        original.get("evidence", []),
        proof.of(candidate, asked.conditions, item["checks"], fresh),
        {spec_rules.shown(condition): mine[i] for i, condition in enumerate(asked.every, 1)},
    )
    return proven


def _selection(
    candidates: list[Candidate],
    conditions: list[spec_rules.Condition],
    judgment: verdict.Judgment,
) -> tuple[list[Candidate], list[int]]:
    """(candidates for the second look, condition numbers to ask): the first `FIT_AUDIT` "fit"
    candidates with all conditions (no "use" without reading the whole README), then candidates
    with an open condition, well-used ones first; at most `CANDIDATES`."""
    labels, states = judgment
    job = 1
    to_ask = [
        job,
        *judging.stated_requirements(conditions),
        *judging.stated_exclusions(conditions),
    ]
    in_order = [
        candidate
        for candidate in candidates
        if candidate["name"] in labels and labels[candidate["name"]][0] in LABELS
    ]
    fits = [candidate for candidate in in_order if labels[candidate["name"]][0] == "fit"]
    today = datetime.now(UTC).date()
    fits.sort(key=lambda candidate: quality.is_neglected(candidate, today))  # these can lead
    fits = fits[:FIT_AUDIT]
    open_by_name = {
        candidate["name"]: {i for i in to_ask if states[candidate["name"]][i] in OPEN}
        for candidate in in_order
    }
    open_by_name |= {candidate["name"]: set(to_ask) for candidate in fits}
    others = [
        candidate
        for candidate in in_order
        if open_by_name[candidate["name"]] and candidate not in fits
    ]
    others.sort(key=lambda candidate: not quality.is_established(candidate, today))
    selected = [*fits, *others][:CANDIDATES]
    numbers = set().union(*(open_by_name[candidate["name"]] for candidate in selected))
    return selected, sorted(numbers)


def _merge(
    candidate: Candidate,
    checks: list[dict[str, Any]],
    asked: Asked,
    states: evidence.States,
) -> tuple[evidence.States, int]:
    """Merge the answers into the candidate's `states`. Returns the state that each asked condition
    has by this look alone and how many the look proved."""
    numbers, conditions, _ = asked
    # the first look used the topics; what they did not prove there, the judge had denied
    fresh = judging.proven(
        {**candidate, "topics": []}, conditions, checks, datetime.now(UTC).date()
    )
    weak = _overruled(candidate, conditions, checks)
    proven = 0
    for i, new in fresh.items():
        first = states[numbers[i - 1]]
        merged = _merged_state("unknown" if i in weak else first, new, numbers[i - 1])
        if merged == new and new != first:
            proven += 1
        states[numbers[i - 1]] = merged
    return fresh, proven


def _still_disputed(
    before: Collection[int], asked: list[int], fresh: evidence.States, states: evidence.States
) -> set[int]:
    """The disputes of the first look that this one did not settle with proof."""
    settled = {asked[i - 1] for i, state in fresh.items() if state in ("met", "violated")}
    return {i for i in before if i not in settled and states[i] not in disputes.SETTLED}


def _overruled(
    candidate: Candidate, asked: list[spec_rules.Condition], checks: list[dict[str, Any]]
) -> set[int]:
    """The numbers of the conditions that only GitHub's topics met in the first look and that the
    judge now calls violated: weaker evidence does not stand against it."""
    by_topics = {
        entry["condition"]
        for entry in candidate.get("evidence", [])
        if (entry["state"], entry["source"]) == ("met", "github")
    }
    denied = {check["c"] for check in checks if check["s"] == "violated"}
    return {
        i
        for i, entry in enumerate(asked, 1)
        if i in denied and spec_rules.shown(entry) in by_topics
    }


def _merged_state(first: evidence.State, new: evidence.State, condition_no: int) -> evidence.State:
    """The condition's state after the second look: an open state takes the new evidence. A
    proven condition (not the job) that the rest of the README violates becomes `evidence.CONFLICT`
    (a "laws are out of scope" note at the end once let a tool get "use"); other evidence stays."""
    if first in OPEN:
        return first if new in OPEN else new
    return evidence.CONFLICT if (first, new) == ("met", "violated") and condition_no > 1 else first


def full_readme(candidate: Candidate) -> str:
    """The candidate's full README (read once per run); the first-look intro if unreadable."""
    return _read_readme(candidate) or _intro(candidate)


def _read_readme(candidate: Candidate) -> str | None:
    """The full README, or None if it cannot be read."""
    try:
        return remote_search.read_github(f"repos/{candidate['name']}/readme", raw=True)
    except errors.ERRORS:
        return None


def _intro(candidate: Candidate) -> str:
    """What the first look read."""
    return str(candidate.get("judge_readme") or "")
