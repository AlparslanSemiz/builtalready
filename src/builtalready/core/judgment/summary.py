"""The verdict as the lines above the list (pure). `verdict` decides; this only words it."""

from builtalready.core.output_types import Coverage, Details, Judge, Label
from builtalready.core.result import Result
from builtalready.core.safe_text import cell, free_text
from builtalready.core.wording import counted

NAMED = 5  # eliminated tools that the output names


def summary_lines(judge: Judge) -> list[str]:
    """The answer first (which tool, what to check), then what it rests on."""
    if not judge.get("verdict"):
        return [f"Verdict: none ({cell(judge.get('reason') or 'the judge did not run')})"]
    detail = judge.get("details")
    if judge["verdict"] == "use" and detail:
        unproven = [text.removeprefix("not: ") for text in detail["exclusions_unknown"]]
        first = f", BUT CHECK FIRST what you excluded: {'; '.join(unproven)}" if unproven else ""
        lines = [f"Verdict: USE {detail['candidate']}{first}"]
    else:
        lines = [f"Verdict: {_head(judge, detail)}"]
        lines += [f"First: {detail['candidate']}"] if detail else []
    lines += _points(detail) if detail else []
    if judge["verdict"] == "use":
        lines += _other_fits(judge)
    return lines


def coverage_line(judge: Judge) -> str:
    """The numbers behind the verdict, for the end of the output; empty without a verdict."""
    return _coverage_text(judge).capitalize() if judge.get("verdict") else ""


def _points(detail: Details) -> list[str]:
    """What is proven and what is open about the first candidate."""
    open_ones = detail["exclusions_unknown"]
    points = {
        "its text says nothing about": [text.removeprefix("not: ") for text in open_ones],
        "not proven": [text for text in detail["unknown"] if text not in open_ones],
        "broken": detail["violated"],
        "caution": detail.get("risks") or [],
        "proven by its own text": detail["proven"],
    }
    return [f"- {name}: {'; '.join(texts)}" for name, texts in points.items() if texts]


def _counts(judge: Judge) -> tuple[dict[Label, int], Coverage]:
    """How many candidates have each label, and what was judged: there with every verdict."""
    if "counts" not in judge or "coverage" not in judge:
        raise KeyError("a verdict without counts or coverage")
    return judge["counts"], judge["coverage"]


def _head(judge: Judge, detail: Details | None) -> str:
    """The verdict in words, with what it rests on."""
    verdict, (count, cover) = judge["verdict"], _counts(judge)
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


def _other_fits(judge: Judge) -> list[str]:
    """The tools with every stated condition proven, if the first is not one, and how many of the
    proven ones say nothing about an exclusion or about what was only assumed."""
    detail, proven = judge.get("details"), judge.get("all_proven", [])
    lines = []
    if proven and detail and detail["candidate"] not in proven:
        lines.append(f"Every stated condition proven: {', '.join(proven)}")
    fits, _ = _counts(judge)
    line = f"{counted(fits.get('fit', 0), 'candidate')} proven for the job and every requirement"
    if count := judge.get("fit_with_open_exclusion", 0):
        line += f", {count} with an exclusion open"
    if count := judge.get("fit_unfinished", 0):
        line += f", {count} unfinished by their own words"
    if count := judge.get("fit_with_open_assumption", 0):
        line += f", {count} without proof of what was assumed"
    return [*lines, line]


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


def eliminated_line(result: Result) -> str:
    """The tools that break a condition, with the judge's reason: a known one that is missing from
    the list would look as if nobody had found it."""
    said = [
        f"{row['name']} ({free_text(str(row.get('judge')).partition(': ')[2])})"
        for row in result["candidates"]
        if str(row.get("judge") or "").startswith("eliminated")
    ]
    more = f", and {len(said) - NAMED} more" if len(said) > NAMED else ""
    return f"Eliminated: {'; '.join(said[:NAMED])}{more}" if said else ""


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
