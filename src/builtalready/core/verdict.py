"""The judge's overall verdict (pure).

The judge's answer becomes evidence (`judging`), candidates are ranked again and the verdict comes
from code, not from what the model says:
- `use`: one candidate has proof for the job AND every stated must, and no stated violation;
- `verify`: a candidate is proven to do the job but a stated must is unknown (the header names the
  candidate and the conditions to check);
- `partial`: no candidate is proven to do the job, but one (not eliminated) proves a must;
- `no-strong-candidate`: no judged candidate is proven to do the job and coverage is sound. A
  search cannot prove absence; this is the honest answer. The line gives the judged, unproven
  (`unknown` label, up to 5 names), eliminated and not judged counts;
- `inconclusive`: only when coverage is broken (`coverage`): a search source failed (scoring
  sources do not count), the model was not used, the judge skipped candidates, or unreadable
  READMEs and name guesses reach `UNREADABLE_RATIO`. One unreadable README or one unproven
  candidate does not break coverage.
"""

from datetime import date
from typing import Any, NamedTuple

from builtalready.core import evidence, judging
from builtalready.core.coverage import missing_sources
from builtalready.core.packages import advisory_note
from builtalready.core.parsing import Candidate, cell
from builtalready.core.prerequisites import heavy
from builtalready.core.ranking import quality_notes
from builtalready.core.spec_rules import Condition

Labels = dict[str, tuple[str, int]]  # name → (label, number of musts met)
Judgment = tuple[Labels, dict[str, dict[int, str]]]  # labels and condition states
Context = tuple[list[tuple[int, Candidate]], list[Condition]]  # pool and conditions
UNREADABLE_RATIO, UNPROVEN_NAMES = 0.2, 5
NEW = 30  # days: a younger repository is shown with a warning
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
    pool: list[tuple[int, Candidate]], condition: list[Condition], data: dict
) -> Judgment:
    """Return proven labels and condition states from the judge's schema-valid answer. Unknown or
    repeated ids are ignored, so the judge cannot invent candidates. Each candidate gets a table
    note (`judge`)."""
    identity, labels, states = dict(pool), {}, {}
    for item in data["items"]:
        a = identity.get(item["id"])
        if a is None or a["name"] in labels:
            continue
        states[a["name"]] = judging.proven(a, condition, item["checks"])
        labels[a["name"]] = judging.label(condition, states[a["name"]])
        a["judge"] = f"{labels[a['name']][0]}: {' '.join(item['why'].split())[:100]}"
    return labels, states


def details(name: str, condition: list[Condition], state: dict[int, str]) -> dict[str, Any]:
    """Split the first candidate's conditions into proven, unknown and violated, plus what to
    verify (unknown stated musts and suspect or conflicting exclusions)."""
    group = {
        "met": "proven",
        "unknown": "unknown",
        "violated": "violated",
        evidence.SUSPECT: "unknown",
        evidence.CONFLICT: "unknown",
    }
    result: dict[str, Any] = {"candidate": name, "proven": [], "unknown": [], "violated": []}
    for i, s in state.items():
        result[group[s]].append(condition[i - 1]["text"])
    texts = [c["text"] for c in condition]
    exclusions = judging.stated_exclusions(condition)
    musts = judging.stated_requirements(condition)
    result["verify"] = [texts[i - 1] for i in musts if state[i] == "unknown"]
    result["verify"] += [
        f"{texts[i - 1]} (GitHub's language field says so; it was excluded)"
        for i in exclusions
        if state[i] == evidence.SUSPECT
    ]
    result["verify"] += [
        f"{texts[i - 1]} (the rest of the README says the opposite)"
        for i, s in state.items()
        if s == evidence.CONFLICT
    ]
    result["exclusions_unknown"] = [texts[i - 1] for i in exclusions if state[i] == "unknown"]
    return result


def coverage(result: dict[str, Any], judged: int, pool_length: int, answer: Answer) -> list[str]:
    """Return the reasons coverage is broken; empty means sound (see the module docstring)."""
    broken = [k for k in missing_sources(result) if k.split(" (")[0] not in SCORING]
    broken += [] if "model" in result["sources_checked"] else ["model"]
    broken += [f"judge {judged}/{pool_length}"] if judged < pool_length else []
    unreadable = answer.readme_unreadable + answer.names_unreadable
    denominator = max(1, pool_length + answer.names_tried)
    if unreadable / denominator >= UNREADABLE_RATIO:
        broken.append(f"unreadable: {unreadable}/{denominator} (README or suggested name)")
    return broken


def decide(labels: Labels, broken: list[str]) -> str:
    """Return the overall verdict (see the module docstring); `broken` lists coverage reasons."""
    plain = [e for e, _ in labels.values()]
    if "fit" in plain:
        return "use"
    if "job_proven" in plain:
        return "verify"
    if any(e in ("partial", "assumption_violated") and n for e, n in labels.values()):
        return "partial"
    return "inconclusive" if broken else "no-strong-candidate"


def apply(
    result: dict[str, Any],
    pool: list[tuple[int, Candidate]],
    condition: list[Condition],
    answer: Answer,
) -> dict[str, Any]:
    """Apply the judge's answer: labels, new order, verdict and coverage summary."""
    judgment = judge_all(pool, condition, answer.data)
    return conclude(
        result, (pool, condition), judgment, coverage(result, len(judgment[0]), len(pool), answer)
    )


def conclude(
    result: dict[str, Any], context: Context, judgment: Judgment, broken: list[str]
) -> dict[str, Any]:
    """Build order, verdict, counts and details from the labels (the second look uses this too)."""
    (pool, condition), (labels, states) = context, judgment
    plain = {name: e for name, (e, _) in labels.items()}
    result["candidates"] = judging.rank_all(
        result["candidates"], plain, {a["name"] for _, a in pool}
    )
    decision = decide(labels, broken)
    leading = next((a for a in result["candidates"] if a["name"] in states), None)
    unproven = [name for name, e in plain.items() if e == "unknown"]
    coverage_ = {"sources": len(result["sources_checked"]), "candidate": len(result["candidates"]),
                 "pool": len(pool), "judged": len(labels), "conditions": len(condition),
                 "unproven": len(unproven), "unproven_names": unproven[:UNPROVEN_NAMES],
                 "not_judged": len(result["candidates"]) - len(labels)}  # fmt: skip
    reason = broken if decision == "inconclusive" else []
    counts = {e: n for e in judging.RANK if e and (n := list(plain.values()).count(e))}
    summary = {"verdict": decision, "reason": reason, "incomplete": broken, "counts": counts,
               "coverage": coverage_, "labels": plain}  # fmt: skip
    if leading is None:
        return summary
    details_ = details(leading["name"], condition, states[leading["name"]])
    return summary | {"details": details_ | {"full_readme": bool(leading.get("full_readme"))}}


def risks(candidate: Candidate, today: date, readme: str = "") -> list[str]:
    """Return the first candidate's risks outside the conditions (a warning, not elimination or
    order): quality notes, known vulnerabilities, heavy prerequisites stated in the README and a
    repository younger than `NEW` days (untested)."""
    created = str(candidate.get("created") or "?")
    age = (today - date.fromisoformat(created)).days if created != "?" else NEW
    full = {"license": "?", "stars": "?"} | candidate
    notes = quality_notes(full, today) + advisory_note(candidate)
    notes += [f"needs {name}" for name in heavy(readme)]
    return notes + ([f"{age}-day-old repository"] if age < NEW else [])


def summary_line(h: dict[str, Any]) -> str:
    """Return the verdict and coverage line above the table (one line)."""
    if not h.get("verdict"):
        return f"Verdict: none ({cell(h.get('reason') or 'the judge did not run')})"
    count, k, d = h["counts"], h["coverage"], h.get("details") or {}
    excluded = ", ".join(d.get("exclusions_unknown", []))
    unknown = f"; no data on these exclusions for the first one: {excluded})" if excluded else ")"
    full = " (no proof in the full README)" if d.get("full_readme") else ""
    head = {
        "use": f"USE ({count.get('fit', 0)} candidate(s) proven for the job and every stated "
        f"condition{unknown}",
        "verify": f"CANDIDATE FOUND, VERIFY: {d.get('candidate')}: "
        f"{', '.join(d.get('verify', []))}{full}",
        "partial": "TAKE A PART OR FORK (no candidate is proven to do the job, some match partly)",
        "no-strong-candidate": (
            f"NO STRONG CANDIDATE (judged {k['judged']}, unproven "
            f"{k['unproven']}: {', '.join(k['unproven_names']) or '-'}; eliminated "
            f"{count.get('eliminated', 0)}; not judged {k['not_judged']})"
        ),
        "inconclusive": f"INCONCLUSIVE ({'; '.join(h['reason'])})",
    }[h["verdict"]]
    coverage_ = (
        f"coverage: {k['sources']} sources, {k['candidate']} candidates, sent to the judge "
        f"{k['pool']}, judged {k['judged']}, conditions {k['conditions']}; eliminated "
        f"{count.get('eliminated', 0)}"
    )
    coverage_ += f"; searches over budget {h['over_budget']}" if h.get("over_budget") else ""
    coverage_ += "".join(f"; {n}" for n in h.get("notes", []))
    return cell(f"Verdict: {head} · {coverage_}{_details_text(d)}")


def _details_text(d: dict[str, Any]) -> str:
    if not d:
        return ""
    parts = [f"{k}: {', '.join(d[k]) or '-'}" for k in ("proven", "unknown", "violated")]
    parts += [f"caution: {', '.join(d['risks'])}"] if d.get("risks") else []
    return f" · first: {d['candidate']}: " + "; ".join(parts)
