"""The verdict as the one line above the table (pure). `verdict` decides; this only words it."""

from typing import Literal

from builtalready.core.output_types import Coverage, Details, Judge, Label
from builtalready.core.safe_text import cell
from builtalready.core.wording import counted


def summary_line(judge: Judge) -> str:
    """Return the verdict and coverage line above the table (one line)."""
    if not judge.get("verdict"):
        return f"Verdict: none ({cell(judge.get('reason') or 'the judge did not run')})"
    detail = judge.get("details")
    return cell(f"Verdict: {_head(judge, detail)} · {_coverage_text(judge)}{_details_text(detail)}")


def summary_lines(judge: Judge) -> list[str]:
    """The same for a terminal: the verdict first, what is proven and what is open about the first
    candidate, then the numbers of the search."""
    if not judge.get("verdict"):
        return [summary_line(judge)]
    lines = [f"Verdict: {_head(judge, detail := judge.get('details'))}"]
    if detail:
        lines.append(f"First: {detail['candidate']}")
        facts = {
            "proven": detail["proven"],
            "not proven": detail["unknown"],
            "broken": detail["violated"],
            "caution": detail.get("risks") or [],
        }
        lines += [f"- {name}: {'; '.join(texts)}" for name, texts in facts.items() if texts]
    return [*lines, _coverage_text(judge).capitalize()]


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
            f"USE{_open_exclusions_count(detail)} ({count.get('fit', 0)} candidate(s) proven for "
            f"the job and every stated requirement{_open_fits(judge)}"
            f"{_open_exclusions_note(detail)})"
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


def _open_exclusions_count(detail: Details | None) -> str:
    count = len(detail["exclusions_unknown"]) if detail else 0
    return f", {counted(count, 'exclusion')} NOT PROVEN" if count else ""


def _open_fits(judge: Judge) -> str:
    """How many of the proven ones say nothing about an exclusion, or about what was only assumed:
    they may well break it. Then also the tools with every point proven, if the first is not one."""
    parts = []
    if count := judge.get("fit_with_open_exclusion", 0):
        parts.append(f"{count} of them with an exclusion open")
    if count := judge.get("fit_with_open_assumption", 0):
        parts.append(f"{count} of them without proof of what was assumed")
    detail, proven = judge.get("details"), judge.get("all_proven", [])
    if proven and detail and detail["candidate"] not in proven:
        parts.append(f"every point proven: {', '.join(proven)}")
    return "".join(f", {part}" for part in parts)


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
