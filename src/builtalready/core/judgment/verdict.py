"""The judge's overall verdict (pure).

The judge's answer becomes evidence (`judging`), candidates are ranked again and the verdict comes
from code, not from what the model says:
- `use`: one candidate has proof for the job AND every stated must, and no stated violation,
  not even one that the judge reports without proof (`disputes`).
- `verify`: a candidate is proven to do the job but a stated must or exclusion is open (the
  header names the candidate and the conditions to check; a text rarely says what a tool does
  without); also when only neglected or unused tools have proof for everything and a well-used
  one does the job;
- `partial`: no candidate is proven to do the job, but one (not eliminated) proves a must;
- `no-strong-candidate`: no judged candidate is proven to do the job and coverage is sound. A
  search cannot prove absence; this is the honest answer. The line gives the judged, unproven
  (`unknown` label, up to 5 names), eliminated and not judged counts;
- `inconclusive`: only when coverage is broken (`coverage`): a search source failed (scoring
  sources do not count), the model was not used, the judge skipped candidates, or too
  much was unreadable (`UNREADABLE_RATIO`): of the READMEs and name guesses, or of the web finds.
  One unreadable README or one unproven candidate does not break coverage.
"""

from collections.abc import Collection, Sequence
from datetime import date
from typing import Any, Literal, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failure, Part, labels, source_of
from builtalready.core.install.brew_search import advisory_note
from builtalready.core.judgment import (
    disputes,
    evidence,
    judged_order,
    judging,
    open_points,
    proof,
    services,
)
from builtalready.core.judgment.evidence import State, States
from builtalready.core.judgment.prerequisites import AHEAD, heavy, maturity_note, unfinished
from builtalready.core.need.spec_rules import Condition, shown
from builtalready.core.output_types import (
    Coverage,
    Evidence,
    Judge,
    Label,
    LeadingConditions,
    Verdict,
)
from builtalready.core.quality import (
    SHELL_AGE,
    SUSPICIOUS,
    is_established,
    is_neglected,
    is_tried,
    is_usage_unread,
    is_use_unknown,
    is_vouched_for,
    quality_notes,
)
from builtalready.core.releases import as_date
from builtalready.core.result import REQUIRED, Result, judge_gap, missing_sources, model_answered
from builtalready.core.wording import counted, cut

Labels = dict[str, tuple[Label, int]]  # name → (label, number of musts met)
WHY_MAX = 100  # characters of the reason of the judge in a row
ALL_PROVEN = 3  # tools named as proven in every point
READ_IN_PART = "the rest of its README was not read"
LANGUAGE_FIELD = "GitHub's language field names it"
UNREADABLE_RATIO = 0.2  # share of unread READMEs and name guesses that breaks coverage
UNPROVEN_NAMES = 5  # unproven candidates named in the result
OLD_RELEASE = 2  # years
NEW = 180  # days: a younger repository is shown with a warning
BURST = 60  # days: a repository with changes in no longer time than this was hardly tried
UNTRIED = (
    "hardly used or no longer maintained: scan it (guarddog), try it and read its code before you "
    "rely on it"
)
FEW_USERS = "few people use it yet: try it before you rely on it"
USE_UNREAD = "it has few stars, and its use could not be read: check that somebody uses it"
SCORING = ("deps.dev", "ecosyste.ms")  # they score but find nothing: failing breaks no coverage
# where `details` lists a condition
COLUMN_OF_STATE: dict[State, Literal["proven", "unknown", "violated"]] = {
    "met": "proven",
    "unknown": "unknown",
    "violated": "violated",
    evidence.SUSPECT: "unknown",
    evidence.CONFLICT: "unknown",
}


class Judgment(NamedTuple):
    """What the judge's answer proves for each candidate (by name)."""

    labels: Labels
    states: dict[str, States]


class Context(NamedTuple):
    """What was judged: the numbered candidates, the conditions, and today."""

    pool: list[tuple[int, Candidate]]
    conditions: list[Condition]
    today: date


class Answer(NamedTuple):
    """The judge's schema-valid answer, the READMEs and name guesses the adapter could not read,
    and the name guesses tried with `repos/` that did not enter the pool (with the pool, the
    coverage denominator)."""

    data: dict[str, Any]
    readme_unreadable: int = 0
    names_unreadable: int = 0
    names_tried: int = 0


def judge_all(
    pool: list[tuple[int, Candidate]],
    conditions: list[Condition],
    data: dict,
    today: date | None = None,
) -> Judgment:
    """Return proven labels and condition states from the judge's schema-valid answer. Unknown or
    repeated ids are ignored, so the judge cannot invent candidates. Each candidate gets a table
    note (`judge`) and the quotes behind its states (`evidence`)."""
    by_id, labels, states = dict(pool), {}, {}
    for item in data["items"]:
        candidate = by_id.get(item["id"])
        if candidate is None or candidate["name"] in labels:
            continue
        name, checks = candidate["name"], item["checks"]
        proven = states[name] = judging.proven(candidate, conditions, checks, today)
        candidate["disputed"] = proof.disputed(candidate, conditions, checks, proven)
        labels[name] = judging.label(conditions, proven, candidate["disputed"])
        candidate["evidence"] = proof.of(candidate, conditions, checks, proven)
        candidate["own_code"] = proof.own_code(candidate, conditions, checks, proven)
        why = cut(item["why"], WHY_MAX)
        candidate["judge"] = open_points.row_note(labels[name][0], conditions, proven, why)
    return Judgment(labels, states)


def details(  # noqa: PLR0913
    name: str,
    conditions: list[Condition],
    states: States,
    disputed: Collection[int] = (),
    *,
    entries: Sequence[Evidence] = (),
) -> LeadingConditions:
    """Split the first candidate's conditions into proven, unknown and violated, plus what to
    verify (`_to_verify`) and the stated exclusions that stay open."""
    texts = [shown(condition) for condition in conditions]
    result: LeadingConditions = {
        "candidate": name,
        "proven": [],
        "unknown": [],
        "violated": [],
        "verify": _to_verify(conditions, states, disputed, entries),
        "exclusions_unknown": [
            texts[i - 1]
            for i in judging.stated_exclusions(conditions)
            if states[i] == "unknown" and i not in disputed
        ],
    }
    for i, state in states.items():
        result[COLUMN_OF_STATE[state]].append(texts[i - 1])
    return result


def _to_verify(
    conditions: list[Condition],
    states: States,
    disputed: Collection[int],
    entries: Sequence[Evidence],
) -> list[str]:
    """What the user has to check: unknown stated musts, what the judge disputes, suspect and
    conflicting states."""
    texts = [shown(condition) for condition in conditions]
    unknown_musts = [
        texts[i - 1]
        for i in judging.stated_requirements(conditions)
        if states[i] == "unknown" and i not in disputed
    ]
    started = {
        entry["condition"]: f"{services.place(entry['source'])} starts it, {entry['quote']}"
        for entry in entries
        if entry["state"] == "suspect" and entry["quote"].startswith("image: ")
    }
    contested = [f"{texts[i - 1]} ({disputes.NOTE})" for i in sorted(disputed)]
    suspects = [
        f"{texts[i - 1]} ({started.get(texts[i - 1], LANGUAGE_FIELD)})"
        for i in judging.stated_exclusions(conditions)
        if states[i] == evidence.SUSPECT
    ]
    conflicts = [
        f"{texts[i - 1]} (the rest of the README says the opposite)"
        for i, state in states.items()
        if state == evidence.CONFLICT
    ]
    return [*unknown_musts, *contested, *suspects, *conflicts]


def _breaks_coverage(failure: Failure) -> bool:
    """A source that finds candidates failed. One lost query breaks coverage only for the sources
    that every query needs."""
    if isinstance(failure, Part):
        return failure.source in REQUIRED
    return source_of(failure) not in SCORING


def coverage(result: Result, judged: int, pool_length: int, answer: Answer) -> list[str]:
    """Return the reasons coverage is broken; empty means sound (see the module docstring)."""
    broken = labels(failure for failure in missing_sources(result) if _breaks_coverage(failure))
    broken += [] if model_answered(result) else ["model"]
    broken += judge_gap(judged, pool_length)
    if result.get("web", {}).get("incomplete") and "web" not in result["unavailable"]:
        broken.append("web")  # it answered, but too many of its finds could not be checked
    unreadable = answer.readme_unreadable + answer.names_unreadable
    denominator = max(1, pool_length + answer.names_tried)
    if unreadable / denominator >= UNREADABLE_RATIO:
        broken.append(f"unreadable: {unreadable}/{denominator} (README or suggested name)")
    return broken


def decide(labels: Labels, broken: list[str]) -> Verdict:
    """Return the overall verdict (see the module docstring); `broken` lists coverage reasons."""
    plain_labels = [label for label, _ in labels.values()]
    if "fit" in plain_labels:
        return "use"
    if "job_proven" in plain_labels:
        return "verify"
    if any(label in ("partial", "assumption_violated") and n for label, n in labels.values()):
        return "partial"
    return "inconclusive" if broken else "no-strong-candidate"


def _open_jobs(candidates: list[Candidate], labels: Labels, conditions: list[Condition]) -> None:
    """After the last look: a tool whose text lacks a word of the job (`open_points.job_gap`,
    `unnamed_object`) stands behind one that names all of it, and its quote is no proof of the
    job."""
    job = conditions[0]["text"]
    able = [
        tool
        for tool in candidates
        if labels.get(tool["name"], ("unknown", 0))[0] in ("fit", "job_proven")
    ]
    gaps = [
        open_points.job_gap(job, tool.get("judge", ""))
        or open_points.unnamed_object(job, tool, able)
        for tool in able
    ]
    for tool, gap in zip(able, gaps, strict=True):
        if not gap:
            continue
        label, met = labels[tool["name"]]
        labels[tool["name"]] = ("job_proven", met)
        tool["job_gap"] = gap
        tool["judge"] = f"job_proven{tool.get('judge', '').removeprefix(label)}"
        said = shown(conditions[0])
        kept = [one for one in tool.get("evidence", []) if one["condition"] != said]
        tool["evidence"] = kept


def conclude(result: Result, context: Context, judgment: Judgment, broken: list[str]) -> Judge:
    """Order the candidates and build verdict, counts and details from the labels (the second look
    uses this too). "use" becomes "verify" if the first candidate cannot carry it
    (`_is_only_to_verify`)."""
    (pool, conditions, today), (labels, states) = context, judgment
    _open_jobs(result["candidates"], labels, conditions)
    result["candidates"] = judged_order.rank_all(
        result["candidates"],
        _standing(result["candidates"], conditions, judgment),
        {candidate["name"] for _, candidate in pool},
        today,
    )
    summary = _summary(result, context, labels, broken)
    leading = next(
        (candidate for candidate in result["candidates"] if candidate["name"] in states), None
    )
    if leading is None:
        return summary
    name = leading["name"]
    first = details(
        name,
        conditions,
        states[name],
        leading.get("disputed", ()),
        entries=leading.get("evidence", ()),
    )
    if gap := leading.get("job_gap"):
        first["proven"] = [text for text in first["proven"] if text != shown(conditions[0])]
        first["verify"].insert(0, f'its text does not name "{gap}", which the job asks for')
    if summary["verdict"] == "use" and _is_only_to_verify(leading, labels, first, today):
        summary["verdict"] = "verify"
    # what is left to check, for a reader of `verify` alone
    open_ones = first["exclusions_unknown"]
    if summary["verdict"] == "use" and open_ones:
        summary["verdict"] = "verify"
    first["verify"] += [text for text in open_ones if text not in first["verify"]]
    summary["fit_with_open_exclusion"] = sum(
        label == "fit" and bool(services.open_exclusions(conditions, states[tool]))
        for tool, (label, _) in labels.items()
    )
    summary["fit_unfinished"] = sum(
        labels[tool["name"]][0] == "fit" and bool(unfinished(_own_words(tool)))
        for tool in result["candidates"]
        if tool["name"] in labels
    )
    summary["fit_with_open_assumption"] = sum(
        label == "fit" and bool(open_points.assumptions(conditions, states[tool]))
        for tool, (label, _) in labels.items()
    )
    summary["all_proven"] = [
        tool
        for candidate in result["candidates"]
        if (tool := candidate["name"]) in states
        and open_points.is_all_proven(labels[tool][0], conditions, states[tool])
        and candidate.get("full_readme") is not False
        and not is_neglected(candidate, today)
        and not unfinished(_own_words(candidate))
    ][:ALL_PROVEN]
    names = [candidate["name"] for candidate in result["candidates"]]
    summary["ruled_out"] = open_points.ruled_out(names, conditions, labels, states)
    summary["details"] = {**first, "full_readme": bool(leading.get("full_readme"))}
    return summary


def _standing(
    candidates: list[Candidate], conditions: list[Condition], judgment: Judgment
) -> judged_order.Standing:
    """name -> (label, number of open points), what the order is built from. Open are: unknown
    stated musts, suspect or conflicting states, and disputed conditions not counted already."""
    labels, states = judgment
    musts = judging.stated_requirements(conditions)
    doubts = [*musts, *judging.stated_exclusions(conditions)]
    disputed = {tool["name"]: tool.get("disputed", ()) for tool in candidates}
    standing: judged_order.Standing = {}
    for name, (label, _) in labels.items():
        state = states[name]
        unknown = sum(state[i] == "unknown" for i in musts)
        unsettled = sum(state[i] in (evidence.SUSPECT, evidence.CONFLICT) for i in doubts)
        contested = sum(state[i] != "unknown" or i not in musts for i in disputed.get(name, ()))
        standing[name] = (label, unknown + unsettled + contested)
    return standing


def _summary(result: Result, context: Context, labels: Labels, broken: list[str]) -> Judge:
    """The verdict with its counts and coverage, before the first candidate's details."""
    pool, conditions, _ = context
    plain_labels: dict[str, Label] = {name: label for name, (label, _) in labels.items()}
    decision = decide(labels, broken)
    unproven = [name for name, label in plain_labels.items() if label == "unknown"]
    searched: Coverage = {
        "sources": len(result["sources_checked"]),
        "candidate": len(result["candidates"]),
        "pool": len(pool),
        "judged": len(labels),
        "conditions": len(conditions),
        "unproven": len(unproven),
        "unproven_names": unproven[:UNPROVEN_NAMES],
        "not_judged": len(result["candidates"]) - len(labels),
    }
    found = list(plain_labels.values())
    counts: dict[Label, int] = {
        label: found.count(label) for label in judged_order.RANK if label in found
    }
    return {
        "verdict": decision,
        "reason": broken if decision == "inconclusive" else [],
        "incomplete": broken,
        "counts": counts,
        "coverage": searched,
        "labels": plain_labels,
    }


def _is_only_to_verify(
    leading: Candidate, labels: Labels, first: LeadingConditions, today: date
) -> bool:
    """Tell whether "use" cannot be said of the first candidate, and write why into its details
    (`first`). A tool with an open condition leads over neglected ones that fit
    (`judged_order.rank_all`): name those. A neglected tool leads: its use itself is what to
    verify (`UNTRIED`), a README proves what a tool promises, not that it works. The same if its
    use is unknown (`USE_UNREAD`) or a deep search could not read its whole README."""
    if labels[leading["name"]][0] != "fit":
        fits = [name for name, (label, _) in labels.items() if label == "fit"]
        first["fit_but_neglected"] = fits
        return True
    if point := _open_point(leading, today):
        first["verify"].append(point)
    return bool(point)


ONLY_A_PART = "by its description it does only a part of the job: is it made for what you need?"


def _open_point(leading: Candidate, today: date) -> str:
    """The first reason why a tool that fits is still to be checked, empty if there is none."""
    if untested := UNTRIED if is_neglected(leading, today) else _untested(leading, today):
        return untested
    if leading.get("match") == "part":
        return ONLY_A_PART
    said = unfinished(f"{_own_words(leading)}\n{leading.get('judge_readme') or ''}")
    if maturity_note(said) == AHEAD:
        return AHEAD
    said = unfinished(_own_words(leading))
    if said and not is_established(leading, today):
        return f"the project calls itself {said}, and few people use it yet"
    if leading.get("full_readme") is False:
        return READ_IN_PART
    return USE_UNREAD if is_use_unknown(leading) else ""


def _untested(candidate: Candidate, today: date) -> str:
    """Why a README alone cannot carry a "use": hardly anybody uses the tool, the repository is a
    few weeks old, or its signs of use are ones that can be bought or made by a script
    (`quality.SUSPICIOUS`)."""
    notes = [note for note in quality_notes(candidate, today) if note in SUSPICIOUS]
    if notes:
        return notes[0]
    created = as_date(candidate.get("created"))
    if created and (today - created).days < SHELL_AGE and not is_vouched_for(candidate):
        return f"{(today - created).days}-day-old repository: stars and downloads prove little yet"
    return "" if is_tried(candidate) or is_usage_unread(candidate) else FEW_USERS


def _own_words(candidate: Candidate) -> str:
    return f"{candidate.get('description') or ''}\n{candidate.get('readme_intro') or ''}"


def risks(candidate: Candidate, today: date, readme: str = "") -> list[str]:
    """Return the first candidate's risks outside the conditions (a warning, not elimination or
    order): quality notes, known vulnerabilities, heavy prerequisites stated in the README and a
    repository younger than `NEW` days (untested)."""
    created = as_date(candidate.get("created"))
    age = (today - created).days if created else NEW
    notes = quality_notes(candidate, today) + advisory_note(candidate)
    settled = " ".join(
        entry["condition"].casefold()
        for entry in candidate.get("evidence") or []
        if entry["state"] == "met" and entry["condition"].startswith("not: ")
    )  # "An optional Redis server" is proven: not "needs Redis" as well
    notes += [f"needs {name}" for name in heavy(readme) if name.casefold() not in settled]
    if said := unfinished(f"{_own_words(candidate)}\n{readme}"):
        notes.append(AHEAD if maturity_note(said) == AHEAD else f"calls itself {said}")
    released = as_date(candidate.get("last_release"))
    if released and (years := (today - released).days // 365) >= OLD_RELEASE:
        notes.append(f"last release {years} years ago")  # a push alone hides it (failsafe)
    if age < NEW:
        notes.append(f"{age}-day-old repository")
    pushed = as_date(candidate.get("last_push"))
    if created and pushed and (active := (pushed - created).days) in range(min(BURST, age // 2)):
        notes.append(f"changed only in its first {counted(active + 1, 'day')}")
    return notes
