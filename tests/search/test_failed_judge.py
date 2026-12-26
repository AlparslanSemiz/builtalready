"""A judge that failed has checked no condition: the result says so in every form."""

import pytest

from builtalready.core.result import ModelState
from builtalready.core.view import json_view, render, terminal
from builtalready.search import pipeline

FAILED = {"verdict": None, "reason": "judge unavailable: time box"}
STATED = {"text": "supports German", "origin": "stated"}
ASSUMED = {"text": "runs locally", "origin": "assumed"}


def _result(need, **fields):
    base = {
        "query": need,
        "candidates": [],
        "unavailable": {},
        "sources_checked": ["model"],
        "model_state": ModelState("answered"),
    }
    base |= {"registry_matches": [], "not_applicable": {}, "model": ""} | fields
    return pipeline._note_incompleteness(base, need, {"used": [], "skipped": []})


@pytest.mark.parametrize(
    ("need", "must"),
    [("parse dates, must support German", []), ("parse dates", [STATED])],
)
def test_stated_conditions_count_as_unchecked(need, must):
    result = _result(need, judge=FAILED, spec={"must": must, "must_not": []})
    assert json_view.build(result)["conditions_checked"] is False
    for text in (terminal.view(result, [], terminal.Screen(200)), render.table(result, [])):
        assert "were not checked (the judge gave no verdict)" in text
        assert "--deep proves them" not in text  # this may have been the deep search


def test_a_condition_that_only_the_model_assumed_is_not_one_of_the_need():
    result = _result("parse dates", judge=FAILED, spec={"must": [ASSUMED], "must_not": []})
    assert "conditions_checked" not in result


def test_a_verdict_means_that_the_conditions_were_checked():
    judge = {"verdict": "inconclusive", "reason": ["judge 1/2"]}
    assert "conditions_checked" not in _result("parse dates, must support German", judge=judge)
