"""The verdict as the one line above the table (pure). `verdict` decides; this only words it."""

from typing import Any

from builtalready.core.safe_text import cell


def summary_line(judge: dict[str, Any]) -> str:
    """Return the verdict and coverage line above the table (one line)."""
    if not judge.get("verdict"):
        return f"Verdict: none ({cell(judge.get('reason') or 'the judge did not run')})"
    detail = judge.get("details") or {}
    return cell(f"Verdict: {_head(judge, detail)} · {_coverage_text(judge)}{_details_text(detail)}")


def _head(judge: dict[str, Any], detail: dict[str, Any]) -> str:
    """The verdict in words, with what it rests on."""
    verdict, count, cover = judge["verdict"], judge["counts"], judge["coverage"]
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
    return {"inconclusive": f"INCONCLUSIVE ({'; '.join(judge['reason'])})"}[verdict]


def _open_exclusions_note(detail: dict[str, Any]) -> str:
    """Name the exclusions that stay open for the first candidate: the user has to check them."""
    open_exclusions = detail.get("exclusions_unknown", [])
    if not open_exclusions:
        return ""
    noun = "exclusion" if len(open_exclusions) == 1 else "exclusions"
    return (
        f"; {noun} that the first one's text does not mention, check yourself: "
        f"{', '.join(open_exclusions)}"
    )


def _verify_head(detail: dict[str, Any]) -> str:
    full_note = " (no proof in the full README)" if detail.get("full_readme") else ""
    neglected = ", ".join(detail.get("fit_but_neglected", []))
    neglected = f"; proven for everything but neglected or unused: {neglected}" if neglected else ""
    return (
        f"CANDIDATE FOUND, VERIFY: {detail.get('candidate')}: "
        f"{', '.join(detail.get('verify', []))}{full_note}{neglected}"
    )


def _coverage_text(judge: dict[str, Any]) -> str:
    """What was searched and judged, with the notes about it."""
    cover = judge["coverage"]
    text = (
        f"coverage: {cover['sources']} sources, {cover['candidate']} candidates, sent to the "
        f"judge {cover['pool']}, judged {cover['judged']}, conditions {cover['conditions']}; "
        f"eliminated {judge['counts'].get('eliminated', 0)}"
    )
    if over_budget := judge.get("over_budget"):
        text += f"; searches over budget {over_budget}"
    return text + "".join(f"; {note}" for note in judge.get("notes", []))


def _details_text(detail: dict[str, Any]) -> str:
    if not detail:
        return ""
    parts = [f"{key}: {', '.join(detail[key]) or '-'}" for key in ("proven", "unknown", "violated")]
    parts += [f"caution: {', '.join(detail['risks'])}"] if detail.get("risks") else []
    return f" · first: {detail['candidate']}: " + "; ".join(parts)
