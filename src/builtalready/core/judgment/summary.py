"""The verdict as the one line above the table (pure). `verdict` decides; this only words it."""

from typing import Literal

from builtalready.core.output_types import Coverage, Details, Judge, Label
from builtalready.core.safe_text import cell


def summary_line(judge: Judge) -> str:
    """Return the verdict and coverage line above the table (one line)."""
    if not judge.get("verdict"):
        return f"Verdict: none ({cell(judge.get('reason') or 'the judge did not run')})"
    detail = judge.get("details")
    return cell(f"Verdict: {_head(judge, detail)} · {_coverage_text(judge)}{_details_text(detail)}")


def _counts(judge: Judge) -> tuple[dict[Label, int], Coverage]:
    """How many candidates have each label, and what was judged: there with every verdict."""
    if "counts" not in judge or "coverage" not in judge:
        raise KeyError("a verdict without counts or coverage")
    return judge["counts"], judge["coverage"]


def _head(judge: Judge, detail: Details | None) -> str:
    """The verdict in words, with what it rests on."""
    verdict, (count, cover) = judge["verdict"], _counts(judge)
    if verdict == "use":
        return (
            f"USE ({count.get('fit', 0)} candidate(s) proven for the job and every stated "
            f"requirement{_open_exclusions_note(detail)})"
        )
    if verdict == "verify":
        return _verify_head(detail)
    if verdict == "partial":
        return "TAKE A PART OR FORK (no candidate is proven to do the job, some match partly)"
    if verdict == "no-strong-candidate":
        return (
            f"NO STRONG CANDIDATE (judged {cover['judged']}, unproven "
            f"{cover['unproven']}: {', '.join(cover['unproven_names']) or '-'}; eliminated "
            f"{count.get('eliminated', 0)}; not judged {cover['not_judged']})"
        )
    return f"INCONCLUSIVE ({'; '.join(judge['reason'])})"


def _open_exclusions_note(detail: Details | None) -> str:
    """Name the exclusions that stay open for the first candidate: the user has to check them."""
    open_exclusions = detail["exclusions_unknown"] if detail else []
    if not open_exclusions:
        return ""
    noun = "exclusion" if len(open_exclusions) == 1 else "exclusions"
    return (
        f"; {noun} that the first one's text does not mention, check yourself: "
        f"{', '.join(open_exclusions)}"
    )


def _verify_head(detail: Details | None) -> str:
    if not detail:
        return "CANDIDATE FOUND, VERIFY"
    full_note = " (no proof in the full README)" if detail["full_readme"] else ""
    neglected = ", ".join(detail.get("fit_but_neglected", []))
    neglected = f"; proven for everything but neglected or unused: {neglected}" if neglected else ""
    return (
        f"CANDIDATE FOUND, VERIFY: {detail['candidate']}: "
        f"{', '.join(detail['verify'])}{full_note}{neglected}"
    )


def _coverage_text(judge: Judge) -> str:
    """What was searched and judged, with the notes about it."""
    counts, cover = _counts(judge)
    text = (
        f"coverage: {cover['sources']} sources, {cover['candidate']} candidates, sent to the "
        f"judge {cover['pool']}, judged {cover['judged']}, conditions {cover['conditions']}; "
        f"eliminated {counts.get('eliminated', 0)}"
    )
    if over_budget := judge.get("over_budget"):
        text += f"; searches over budget {over_budget}"
    return text + "".join(f"; {note}" for note in judge.get("notes", []))


def _details_text(detail: Details | None) -> str:
    if not detail:
        return ""
    columns: tuple[Literal["proven", "unknown", "violated"], ...] = (
        "proven",
        "unknown",
        "violated",
    )
    parts = [f"{column}: {', '.join(detail[column]) or '-'}" for column in columns]
    if risks := detail.get("risks"):
        parts.append(f"caution: {', '.join(risks)}")
    return f" · first: {detail['candidate']}: " + "; ".join(parts)
