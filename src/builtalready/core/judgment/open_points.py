"""What stays unproven about a tool that fits (pure): the verdict line and the row say it, so that
"use" is not read as "everything is proven"."""

import re
from collections.abc import Iterable

from builtalready.core.candidate import Candidate
from builtalready.core.judgment import evidence, judging, services
from builtalready.core.judgment.evidence import States
from builtalready.core.need.spec_rules import Condition, shown
from builtalready.core.output_types import Label

RULED_OUT = 10  # tools that are named

MISSING = re.compile(
    r"([^,;.()]{2,40}?)\s+(?:is\s+|are\s+)?not\s+(?:\w+ly\s+)?(?:mentioned|named|stated|shown)\b"
    r"|(?:\bno\s+mention\s+of|(?:\bnot|n['\u2019]t)\s+(?:mention|name|state))\s+([^,;.()]{2,40})",
    re.IGNORECASE,
)
# "into pandas", "from a PDF": what the job works on; a verb after "to" has too many synonyms
OBJECT = re.compile(r"\b(?:into|from|as|with)\s+(?:an?\s+|the\s+)?([\w.+#-]+)", re.IGNORECASE)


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


def job_gap(job: str, why: str) -> str:
    """The word of the job that the judge itself did not find ("pandas not mentioned"), else empty:
    then a quote about the rest of the job is no proof of all of it."""
    wanted = evidence.meaningful(job)
    for match in MISSING.finditer(why):
        said = evidence.meaningful(match[1] or match[2])
        if gap := next((word for word in said[-2:] if word in wanted), ""):
            return gap
    return ""


def unnamed_object(job: str, candidate: Candidate, others: Iterable[Candidate]) -> str:
    """The thing in the job ("into pandas") that nothing in this tool's text names, though the
    text of another tool that does the job does; else empty. Whether the judge noticed it does not
    matter."""
    own = _text(candidate)
    objects = [stem for word in OBJECT.findall(job) for stem in evidence.meaningful(word)]
    missing = [stem for stem in objects if not _names(own, stem)]
    return next((stem for stem in missing if any(_names(_text(one), stem) for one in others)), "")


def _text(candidate: Candidate) -> str:
    return " ".join(map(str, judging.candidate_data(candidate).values()))


def _names(text: str, stem: str) -> bool:
    return any(evidence.same_stem(stem, word) for word in evidence.meaningful(text))


def is_all_proven(label: Label, conditions: list[Condition], states: States) -> bool:
    """Is every stated condition proven, the exclusions too? What the model only assumed does not
    count: the user never said it."""
    return label == "fit" and not services.open_exclusions(conditions, states)


def ruled_out(
    names: Iterable[str],
    conditions: list[Condition],
    labels: dict[str, tuple[Label, int]],
    states: dict[str, States],
) -> list[str]:
    """Which tools break a stated condition, and which one: "o/a: breaks `not: requires Redis`"."""
    return [
        f"{name}: breaks `{shown(conditions[i - 1])}`"
        for name in names
        if name in states and labels[name][0] == "eliminated"
        for i, state in list(states[name].items())
        if state == "violated" and conditions[i - 1]["origin"] == "stated"
    ][:RULED_OUT]
