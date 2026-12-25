"""The judge's overall verdict (pure).

The judge's answer becomes evidence (`judging`), candidates are ranked again and the verdict comes
from code, not from what the model says:
- `use`: one candidate has proof for the job AND every stated must, and no stated violation,
  not even one that the judge reports without proof (`disputes`).
  An exclusion that a text never mentions stays open, so the line says "every stated
  requirement", never "condition", and names the open exclusions of the first candidate;
- `verify`: a candidate is proven to do the job but a stated must is unknown (the header names the
  candidate and the conditions to check); also when only neglected or unused tools have proof for
  everything and a well-used one does the job;
- `partial`: no candidate is proven to do the job, but one (not eliminated) proves a must;
- `no-strong-candidate`: no judged candidate is proven to do the job and coverage is sound. A
  search cannot prove absence; this is the honest answer. The line gives the judged, unproven
  (`unknown` label, up to 5 names), eliminated and not judged counts;
- `inconclusive`: only when coverage is broken (`coverage`): a search source failed (scoring
  sources do not count), the model was not used, the judge skipped candidates, or unreadable
  READMEs and name guesses reach `UNREADABLE_RATIO`. One unreadable README or one unproven
  candidate does not break coverage.
"""

from collections.abc import Collection
from datetime import date
from typing import Any, NamedTuple

from builtalready.core.install.packages import advisory_note
from builtalready.core.judgment import disputes, evidence, judging, proof
from builtalready.core.judgment.coverage import missing_sources
from builtalready.core.judgment.prerequisites import heavy
from builtalready.core.need.spec_rules import Condition
from builtalready.core.output_types import Verdict
from builtalready.core.parsing import Candidate, cell
from builtalready.core.quality import is_neglected, quality_notes
from builtalready.core.releases import as_date

Labels = dict[str, tuple[str, int]]  # name → (label, number of musts met)
Judgment = tuple[Labels, dict[str, dict[int, str]]]  # labels and condition states
Context = tuple[list[tuple[int, Candidate]], list[Condition], date]  # pool, conditions, today
UNREADABLE_RATIO, UNPROVEN_NAMES = 0.2, 5
NEW = 30  # days: a younger repository is shown with a warning
UNTRIED = (
    "hardly used or no longer maintained: scan it (guarddog), try it and read its code before you "
    "rely on it"
)
SCORING = ("deps.dev", "ecosyste.ms")  # they score but find nothing: failing breaks no coverage


class Answer(NamedTuple):
    """The judge's schema-valid answer, the READMEs and name guesses the adapter could not read,
    and the name guesses tried with `repos/` that did not enter the pool (with the pool, the
    coverage denominator)."""

    data: dict[str, Any]
    readme_unreadable: int = 0
    names_unreadable: int = 0
    names_tried: int = 0


def judge_all(
    pool: list[tuple[int, Candidate]], conditions: list[Condition], data: dict
) -> Judgment:
    """Return proven labels and condition states from the judge's schema-valid answer. Unknown or
    repeated ids are ignored, so the judge cannot invent candidates. Each candidate gets a table
    note (`judge`) and the quotes behind its states (`evidence`)."""
    by_id, labels, states = dict(pool), {}, {}
    for item in data["items"]:
        candidate = by_id.get(item["id"])
        if candidate is None or candidate["name"] in labels:
            continue
        states[candidate["name"]] = judging.proven(candidate, conditions, item["checks"])
        candidate["disputed"] = proof.disputed(
            candidate, conditions, item["checks"], states[candidate["name"]]
        )
        labels[candidate["name"]] = judging.label(
            conditions, states[candidate["name"]], candidate["disputed"]
        )
        candidate["evidence"] = proof.of(
            candidate, conditions, item["checks"], states[candidate["name"]]
        )
        candidate["judge"] = (
            f"{labels[candidate['name']][0]}: {' '.join(item['why'].split())[:100]}"
        )
    return labels, states


def details(
    name: str,
    conditions: list[Condition],
    states: dict[int, str],
    disputed: Collection[int] = (),
) -> dict[str, Any]:
    """Split the first candidate's conditions into proven, unknown and violated, plus what to
    verify (unknown stated musts, suspect or conflicting exclusions and what the judge
    disputes)."""
    bucket = {
        "met": "proven",
        "unknown": "unknown",
        "violated": "violated",
        evidence.SUSPECT: "unknown",
        evidence.CONFLICT: "unknown",
    }
    result: dict[str, Any] = {"candidate": name, "proven": [], "unknown": [], "violated": []}
    for i, state in states.items():
        result[bucket[state]].append(conditions[i - 1]["text"])
    texts = [condition["text"] for condition in conditions]
    exclusions = judging.stated_exclusions(conditions)
    musts = judging.stated_requirements(conditions)
    result["verify"] = [texts[i - 1] for i in musts if states[i] == "unknown" and i not in disputed]
    result["verify"] += [f"{texts[i - 1]} ({disputes.NOTE})" for i in sorted(disputed)]
    result["verify"] += [
        f"{texts[i - 1]} (GitHub's language field says so; it was excluded)"
        for i in exclusions
        if states[i] == evidence.SUSPECT
    ]
    result["verify"] += [
        f"{texts[i - 1]} (the rest of the README says the opposite)"
        for i, state in states.items()
        if state == evidence.CONFLICT
    ]
    result["exclusions_unknown"] = [
        texts[i - 1] for i in exclusions if states[i] == "unknown" and i not in disputed
    ]
    return result


def coverage(result: dict[str, Any], judged: int, pool_length: int, answer: Answer) -> list[str]:
    """Return the reasons coverage is broken; empty means sound (see the module docstring)."""
    broken = [name for name in missing_sources(result) if name.split(" (")[0] not in SCORING]
    broken += [] if "model" in result["sources_checked"] else ["model"]
    broken += [f"judge {judged}/{pool_length}"] if judged < pool_length else []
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


def conclude(
    result: dict[str, Any], context: Context, judgment: Judgment, broken: list[str]
) -> dict[str, Any]:
    """Build order, verdict, counts and details from the labels (the second look uses this too).
    If a well-used tool with an open condition leads (`judging.rank_all`), "use" becomes "verify"
    and the details name the neglected tools that fit; if a neglected one leads, its use itself is
    what to verify (`UNTRIED`): a README proves what a tool promises, not that it works."""
    (pool, conditions, today), (labels, states) = context, judgment
    plain_labels = {name: label for name, (label, _) in labels.items()}
    musts = judging.stated_requirements(conditions)
    doubts = [*musts, *judging.stated_exclusions(conditions)]
    disputed = {tool["name"]: tool.get("disputed", ()) for tool in result["candidates"]}
    standing = {
        name: (
            label,
            sum(states[name][i] == "unknown" for i in musts)
            + sum(states[name][i] in (evidence.SUSPECT, evidence.CONFLICT) for i in doubts)
            + sum(states[name][i] != "unknown" or i not in musts for i in disputed.get(name, ())),
        )
        for name, label in plain_labels.items()
    }
    result["candidates"] = judging.rank_all(
        result["candidates"],
        standing,
        {candidate["name"] for _, candidate in pool},
        today,
    )
    decision = decide(labels, broken)
    leading = next(
        (candidate for candidate in result["candidates"] if candidate["name"] in states), None
    )
    unproven = [name for name, label in plain_labels.items() if label == "unknown"]
    coverage_ = {"sources": len(result["sources_checked"]), "candidate": len(result["candidates"]),
                 "pool": len(pool), "judged": len(labels), "conditions": len(conditions),
                 "unproven": len(unproven), "unproven_names": unproven[:UNPROVEN_NAMES],
                 "not_judged": len(result["candidates"]) - len(labels)}  # fmt: skip
    reason = broken if decision == "inconclusive" else []
    counts = {
        label: n
        for label in judging.RANK
        if label and (n := list(plain_labels.values()).count(label))
    }
    summary = {"verdict": decision, "reason": reason, "incomplete": broken, "counts": counts,
               "coverage": coverage_, "labels": plain_labels}  # fmt: skip
    if leading is None:
        return summary
    details_ = details(
        leading["name"], conditions, states[leading["name"]], leading.get("disputed", ())
    )
    if decision == "use" and plain_labels[leading["name"]] != "fit":
        fits = [name for name, label in plain_labels.items() if label == "fit"]
        summary["verdict"], details_["fit_but_neglected"] = "verify", fits
    elif decision == "use" and is_neglected(leading, today):
        summary["verdict"] = "verify"
        details_["verify"] = [*details_["verify"], UNTRIED]
    return summary | {"details": details_ | {"full_readme": bool(leading.get("full_readme"))}}


def risks(candidate: Candidate, today: date, readme: str = "") -> list[str]:
    """Return the first candidate's risks outside the conditions (a warning, not elimination or
    order): quality notes, known vulnerabilities, heavy prerequisites stated in the README and a
    repository younger than `NEW` days (untested)."""
    created = as_date(candidate.get("created"))
    age = (today - created).days if created else NEW
    padded = {"license": "?", "stars": "?"} | candidate
    notes = quality_notes(padded, today) + advisory_note(candidate)
    notes += [f"needs {name}" for name in heavy(readme)]
    return notes + ([f"{age}-day-old repository"] if age < NEW else [])


def summary_line(judge: dict[str, Any]) -> str:
    """Return the verdict and coverage line above the table (one line)."""
    if not judge.get("verdict"):
        return f"Verdict: none ({cell(judge.get('reason') or 'the judge did not run')})"
    count, cover, detail = judge["counts"], judge["coverage"], judge.get("details") or {}
    open_exclusions = detail.get("exclusions_unknown", [])
    noun = "exclusion" if len(open_exclusions) == 1 else "exclusions"
    closing = (
        f"; {noun} that the first one's text does not mention, check yourself: "
        f"{', '.join(open_exclusions)})"
        if open_exclusions
        else ")"
    )
    neglected = ", ".join(detail.get("fit_but_neglected", []))
    neglected = f"; proven for everything but neglected or unused: {neglected}" if neglected else ""
    full_note = " (no proof in the full README)" if detail.get("full_readme") else ""
    head = {
        "use": f"USE ({count.get('fit', 0)} candidate(s) proven for the job and every stated "
        f"requirement{closing}",
        "verify": f"CANDIDATE FOUND, VERIFY: {detail.get('candidate')}: "
        f"{', '.join(detail.get('verify', []))}{full_note}{neglected}",
        "partial": "TAKE A PART OR FORK (no candidate is proven to do the job, some match partly)",
        "no-strong-candidate": (
            f"NO STRONG CANDIDATE (judged {cover['judged']}, unproven "
            f"{cover['unproven']}: {', '.join(cover['unproven_names']) or '-'}; eliminated "
            f"{count.get('eliminated', 0)}; not judged {cover['not_judged']})"
        ),
        "inconclusive": f"INCONCLUSIVE ({'; '.join(judge['reason'])})",
    }[judge["verdict"]]
    coverage_ = (
        f"coverage: {cover['sources']} sources, {cover['candidate']} candidates, sent to the "
        f"judge {cover['pool']}, judged {cover['judged']}, conditions {cover['conditions']}; "
        f"eliminated {count.get('eliminated', 0)}"
    )
    coverage_ += (
        f"; searches over budget {judge['over_budget']}" if judge.get("over_budget") else ""
    )
    coverage_ += "".join(f"; {note}" for note in judge.get("notes", []))
    return cell(f"Verdict: {head} · {coverage_}{_details_text(detail)}")


def _details_text(detail: dict[str, Any]) -> str:
    if not detail:
        return ""
    parts = [f"{key}: {', '.join(detail[key]) or '-'}" for key in ("proven", "unknown", "violated")]
    parts += [f"caution: {', '.join(detail['risks'])}"] if detail.get("risks") else []
    return f" · first: {detail['candidate']}: " + "; ".join(parts)
