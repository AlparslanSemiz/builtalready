"""One tool as text (pure), for `builtalready check`: facts, then what is proven, broken, open."""

from datetime import date

from builtalready.core import quality
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.result import Result, reasons_of
from builtalready.core.safe_text import sanitize
from builtalready.core.view import brief, render
from builtalready.core.wording import counted

ACTIVE, STALE = 365, 2 * 365  # days since the last push or release
ONE_ONLY = 'Only this tool was looked at. To compare: builtalready "what you need"'


def view(result: Result, today: date) -> str:
    """The text of the result with its one candidate."""
    row = result["candidates"][0]
    rows = [f"INCOMPLETE: {'; '.join(reasons)}"] if (reasons := reasons_of(result)) else []
    rows += [f"{row['name']}  {row['url']}", _description(row), ""]
    rows += [f"In short: {_summary(row, today)}"]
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
        ("use", brief.use(row)),
        ("scorecard", _scorecard(row)),
        ("packages", "; ".join(ownership.names(row))),
    ]


def _description(row: Candidate) -> str:
    """Its own words, marked as such: a reader may be an agent."""
    said = " ".join(sanitize(str(row.get("description") or "")).split())
    return f'says of itself: "{said}"' if said else "no description"


def _scorecard(row: Candidate) -> str:
    score = str(row.get("scorecard", "?"))
    return (
        f"{score} of 10 (OpenSSF: how the project guards its code)" if score[:1].isdigit() else ""
    )


def _summary(row: Candidate, today: date) -> str:
    """The answer in one line: is it alive, do many use it, is there a warning?"""
    last = quality.last_date(row)
    days = (today - last).days if last else None
    words = [
        "only maintained, the project says"
        if row.get("in_maintenance")
        else "given up by the project"
        if quality.is_given_up(row)
        else "activity unknown"
        if days is None
        else "active"
        if days <= ACTIVE
        else "quiet"
        if days <= STALE
        else "not updated for years",
        "well known or much used" if render.is_well_known(row) else "not widely known",
    ]
    count = len(quality.split_notes(row)[1])
    return ", ".join([*words, "no warnings" if not count else counted(count, "warning")])


def _said(condition: str) -> str:
    """The condition; an exclusion ("not: requires Redis") says that it is one."""
    return (
        f"{rest} (you do not want this)"
        if (rest := condition.removeprefix("not: ")) != condition
        else condition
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
        if entry["quote"]
        else f" ({entry['source']})"
        for entry in evidence
    }
    own = {entry["condition"] for entry in evidence if entry["kind"] == "job"}
    rows = ["", "Conditions, by its own text:"]
    for state, texts in (
        ("met", details["proven"]),
        ("BROKEN", details["violated"]),
        ("not mentioned", [*details["exclusions_unknown"], *details["unknown"]]),
    ):
        stated = [text for text in dict.fromkeys(texts) if text not in own]
        rows += [f"- {state}: {_said(text)}{quotes.get(text, '')}" for text in stated]
    return [*rows, ""]
