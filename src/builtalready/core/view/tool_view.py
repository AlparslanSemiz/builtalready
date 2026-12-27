"""One tool as text (pure), for `builtalready check`: facts, then what is proven, broken, open."""

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.result import Result, reasons_of
from builtalready.core.safe_text import sanitize
from builtalready.core.view import brief, render

ONE_ONLY = 'Only this tool was looked at. To compare: builtalready "what you need"'


def view(result: Result) -> str:
    """The text of the result with its one candidate."""
    row = result["candidates"][0]
    rows = [f"INCOMPLETE: {'; '.join(reasons)}"] if (reasons := reasons_of(result)) else []
    rows += [f"{row['name']}  {row['url']}", str(row.get("description") or "?"), ""]
    rows += [f"{name:<11}{value}" for name, value in _facts(row) if value not in ("", "?")]
    rows += _conditions(result)
    _, warnings = quality.split_notes(row)
    command, doubt = brief.install(row)
    rows += [f"! {warning}" for warning in [*warnings, *([doubt] if doubt else [])]]
    rows += [f"install:   {command}"] if command else []
    return "\n".join(sanitize(line) for line in [*rows, "", ONE_ONLY])


def _facts(row: Candidate) -> list[tuple[str, str]]:
    stars = row.get("stars")
    return [
        ("stars", f"{stars:,}" if isinstance(stars, int) else "?"),
        ("license", str(row.get("license", "?"))),
        ("last push", str(row.get("last_push", "?"))),
        ("released", str(row.get("last_release", "?"))),
        ("use", str(render.metric(row, "usage")).removeprefix("? · ")),
        ("scorecard", str(row.get("scorecard", "?"))),
        ("packages", "; ".join(ownership.names(row))),
    ]


def _said(condition: str) -> str:
    """The condition; an exclusion as it was given: "not: requires Redis" is `--must-not`."""
    return (
        f"must not: {rest}" if (rest := condition.removeprefix("not: ")) != condition else condition
    )


def _conditions(result: Result) -> list[str]:
    """Each condition with its state; for a proven or broken one the quote."""
    if "judge" not in result:
        return []
    details = result["judge"].get("details")
    if not details:
        return ["", f"Conditions: not checked ({result['judge'].get('reason')})"]
    evidence = result["candidates"][0].get("evidence") or []
    quotes = {
        entry["condition"]: f': "{entry["quote"]}" ({entry["source"]})'
        for entry in evidence
        if entry["quote"]
    }
    own = {entry["condition"] for entry in evidence if entry["kind"] == "job"}
    rows = ["", "Conditions, by its own text:"]
    for state, texts in (
        ("met", details["proven"]),
        ("BROKEN", details["violated"]),
        ("not said", [*details["exclusions_unknown"], *details["unknown"]]),
    ):
        stated = [text for text in dict.fromkeys(texts) if text not in own]
        rows += [f"- {state}: {_said(text)}{quotes.get(text, '')}" for text in stated]
    return [*rows, ""]
