"""What stays unproven about a tool that fits (pure): the verdict line and the row say it, so that
"use" is not read as "everything is proven"."""

from builtalready.core.judgment import judging, services
from builtalready.core.judgment.evidence import States
from builtalready.core.need.spec_rules import Condition, shown
from builtalready.core.output_types import Label


def assumptions(conditions: list[Condition], states: States) -> list[str]:
    """The requirements that the model read into the need ("for a team" → shares passwords in a
    team) and that nothing proves. They do not block "use", but the user may well mean them."""
    return [
        shown(condition)
        for i, condition in enumerate(conditions, 1)
        if condition["kind"] == "must" and condition["origin"] != "stated" and states[i] != "met"
    ]


def row_note(label: Label, conditions: list[Condition], states: States, why: str) -> str:
    """The note in the row of a judged candidate: its label, the points that stay open if it does
    the job, and the judge's reason."""
    if states.get(1) != "met":
        return f"{label}: {why}"
    exclusions = [
        shown(conditions[i - 1])
        for i in judging.stated_exclusions(conditions)
        if states[i] == "unknown"
    ]
    points = [f"open: {'; '.join(exclusions)}"] if exclusions else []
    # an eliminated tool breaks a condition; that says enough
    musts = [] if label == "eliminated" else judging.stated_requirements(conditions)
    if missing := [shown(conditions[i - 1]) for i in musts if states[i] != "met"]:
        points.append(f"not proven: {'; '.join(missing)}")
    if assumed := assumptions(conditions, states):
        points.append(f"assumed, not proven: {'; '.join(assumed)}")
    return f"{label}{f' ({", ".join(points)})' if points else ''}: {why}"


def is_all_proven(label: Label, conditions: list[Condition], states: States) -> bool:
    """Is every condition of the need proven, the exclusions and the assumed ones too?"""
    open_ones = services.open_exclusions(conditions, states) or assumptions(conditions, states)
    return label == "fit" and not open_ones
