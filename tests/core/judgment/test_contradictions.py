"""Checks of the judge that contradict each other, and plans that are no features."""

import pytest

from builtalready.core.judgment import verdict

CONDITIONS = [
    {"kind": "job", "text": "sync files", "origin": "stated"},
    {"kind": "must", "text": "works offline", "origin": "stated"},
]
JOB = {"c": 1, "s": "met", "q": "sync files between hosts"}
MET = {"c": 2, "s": "met", "q": "works offline on every host"}
VIOLATED = {"c": 2, "s": "violated", "q": "does not work offline"}


def _label(readme: str, checks: list[dict]) -> str:
    row = {"name": "o/a", "description": "sync files between hosts", "judge_readme": readme}
    answer = {"items": [{"id": 1, "checks": [JOB, *checks], "why": "x"}]}
    return verdict.judge_all([(1, row)], CONDITIONS, answer).labels["o/a"][0]


@pytest.mark.parametrize("checks", [[MET, VIOLATED], [VIOLATED, MET]])
def test_two_proven_opposite_answers_do_not_depend_on_their_order(checks):
    text = "It works offline on every host. The search does not work offline."
    assert _label(text, checks) == "job_proven"


@pytest.mark.parametrize(
    ("line", "label"), [("- [x] works offline", "fit"), ("- [ ] works offline", "job_proven")]
)
def test_an_unticked_task_proves_nothing(line, label):
    assert _label(f"## Roadmap\n{line}", [{"c": 2, "s": "met", "q": "works offline"}]) == label
