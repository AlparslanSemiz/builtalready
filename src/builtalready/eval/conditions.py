"""Conditions and verdicts of the exam (pure).

A question may carry optional fields: `violating` and `near` (lists of "owner/name: reason"
strings), `note = "inconclusive"` and `spec` (a human-written spec for the oracle arm). They are
checked and only the given ones are kept.

Per arm the module counts: whether a repository that breaks a condition is in the top 3
(`violating_top3`); whether a near but unfit repository is in the top 3 (`near_top3`); the spread
of the judge's verdicts (with a tool: `use`, `verify`, wrong `no-strong-candidate`,
`inconclusive`, and the label of the accepted tool; without a tool: right `no-strong-candidate`,
`verify`, wrong `use`; `partial` has its own column in both); and the questions where the judge
failed. Questions with `note = "inconclusive"` get their own row and stay out of the other
denominators. No query text and no repository name is written."""

import re
from collections import Counter
from typing import Any

from builtalready.core.parsing import cell

WITH_REPO = re.compile(r"^([\w.-]+/[\w.-]+): \S")  # "owner/name: reason"
LISTS = ("violating", "near")


def fields(number: int, question: dict[str, Any]) -> dict[str, Any]:
    """Return the optional fields of a question, checked.

    A malformed field raises `ValueError`; the message holds no query text. The lists become
    sorted sets of repository names in lower case. `spec` passes as it is (`exam._specs` checks
    it against the schema; if it is malformed, only that question is unmeasured on the oracle
    arm). Only the given fields are returned."""
    result: dict[str, Any] = {}
    for field in LISTS:
        value = question.get(field) or []
        value = value if isinstance(value, list) else [None]
        names = [
            match[1].lower()
            for entry in value
            if isinstance(entry, str) and (match := WITH_REPO.match(entry))
        ]
        if len(names) != len(value):
            raise ValueError(
                f'question {number}: {field} is not a list of "owner/name: reason" strings'
            )
        result[field] = sorted(set(names))
    if (note := question.get("note")) not in (None, "inconclusive"):
        raise ValueError(f'question {number}: note can only be "inconclusive"')
    result |= {"inconclusive": note == "inconclusive", "spec": question.get("spec")}
    # only the given ones
    return {key: content for key, content in result.items() if content not in (None, [], False)}


def measurement_extras(
    question: dict[str, Any], result: dict[str, Any], unmeasured: bool
) -> dict[str, Any]:
    """Return the condition extras of one measurement.

    They are: whether a violating and a near repository is in the top 3 (None if the question
    has no such list or the measurement is unmeasured), the judge's verdict (None without a
    judge), whether the judge failed, and the judge's label of the first accepted tool (None if
    it was not judged)."""
    top3 = {str(candidate["name"]).lower() for candidate in result["candidates"][:3]}

    def in_top3(field: str) -> bool | None:
        return None if unmeasured or not question.get(field) else bool(top3 & set(question[field]))

    judge = result.get("judge") or {}
    labels = {str(name).lower(): label for name, label in (judge.get("labels") or {}).items()}
    accepted_label = next(
        (labels[repo.lower()] for repo in question.get("accepted") or [] if repo.lower() in labels),
        None,
    )
    return {
        "violating_top3": in_top3("violating"),
        "near_top3": in_top3("near"),
        "verdict": judge.get("verdict"),
        "judge_failed": "judge" in result and not judge.get("verdict"),
        "accepted_label": accepted_label,
        "inconclusive": bool(question.get("inconclusive")),
    }


def counts(group: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the condition counts of an arm. An unmeasured measurement is in no denominator."""
    measured = [measurement for measurement in group if measurement["status"] != "unmeasured"]
    conclusive = [measurement for measurement in measured if not measurement.get("inconclusive")]

    def ratio(field: str) -> dict[str, int]:
        given = [
            measurement[field] for measurement in conclusive if measurement.get(field) is not None
        ]
        return {"n": len(given), "top3": sum(given)}

    def spread(selected: list[dict[str, Any]], field: str = "verdict") -> dict[str, int]:
        return dict(
            Counter(str(measurement[field]) for measurement in selected if measurement.get(field))
        )

    with_tool = [measurement for measurement in conclusive if not measurement["none"]]
    return {
        "violating": ratio("violating_top3"),
        "near": ratio("near_top3"),
        "verdict_tool": spread(with_tool),
        "accepted_label": spread(with_tool, "accepted_label"),
        "verdict_missing": spread(
            [measurement for measurement in conclusive if measurement["none"]]
        ),
        "verdict_unclear": spread(
            [measurement for measurement in measured if measurement.get("inconclusive")]
        ),
        "judge_failed": sum(bool(measurement.get("judge_failed")) for measurement in measured),
    }


FIELDS = ("verdict_tool", "verdict_missing", "verdict_unclear", "judge_failed")
TITLE = (
    "| arm | violating in top 3 | near in top 3 (no-tool questions) | tool exists: use / verify / "
    "wrong no-strong-candidate / inconclusive / with verdict | label of the accepted tool | "
    "no tool: right no-strong-candidate / verify / wrong use / with verdict | "
    "partial: tool exists / none | judge failed | note=inconclusive |"
)


def table(now: dict[str, dict[str, Any]]) -> str:
    """Return the table of conditions and verdicts per arm; empty if no arm has data."""
    rows = []
    for mode, counted in now.items():
        condition = counted.get("conditions") or {}
        if not any(
            condition.get(field, {}).get("n") for field in ("violating", "near")
        ) and not any(condition.get(field) for field in FIELDS):
            continue
        tool, absent = condition["verdict_tool"], condition["verdict_missing"]
        verdicts = ("use", "verify", "no-strong-candidate", "inconclusive")
        cells = [
            f"{condition['violating']['top3']}/{condition['violating']['n']}",
            f"{condition['near']['top3']}/{condition['near']['n']}",
            " / ".join(str(tool.get(verdict, 0)) for verdict in verdicts)
            + f" / {sum(tool.values())}",
            _spread(condition["accepted_label"]),
            " / ".join(
                str(absent.get(verdict, 0)) for verdict in ("no-strong-candidate", "verify", "use")
            )
            + f" / {sum(absent.values())}",
            f"{tool.get('partial', 0)} / {absent.get('partial', 0)}",
            str(condition["judge_failed"]),
            _spread(condition["verdict_unclear"]),
        ]
        rows.append(f"| {cell(mode)} | " + " | ".join(cells) + " |")
    if not rows:
        return ""
    return "Conditions and verdicts:\n\n" + "\n".join([TITLE, "|---" * 9 + "|", *rows])


def _spread(tally: dict[str, int]) -> str:
    return ", ".join(f"{label} {n}" for label, n in sorted(tally.items())) or "-"
