"""Scoring rules for gold queries (no network)."""

from builtalready.core import candidate_rows
from builtalready.core.failures import Side
from builtalready.core.result import ModelState
from builtalready.eval import gold_queries
from tests import factories


def test_hit_looks_at_the_top_10_ignoring_case():
    candidates = [candidate_rows.empty_candidate(f"x/a{i}", "") for i in range(12)]
    assert gold_queries.hit(candidates, ["X/A3"]) == (4, candidates[3])
    assert gold_queries.hit(candidates, ["x/a11"]) is None  # rank 12: outside the top 10


def test_report_decision_comes_from_core_queries_only():
    a = candidate_rows.empty_candidate("o/right", "")
    a["sources"] = ["github-search"]
    empty = {"candidates": [], "sources_checked": ["github-search", "hn"], "unavailable": {}}
    missing = {**empty, "unavailable": {"hn": "403"}}
    full = {**missing, "candidates": [a]}  # hn was unavailable but the answer is in the top 10
    core = {"text": "q", "accepted": ["o/right"], "core": True}
    trial = {**core, "text": "d", "core": False}
    report, code = gold_queries.measurement_report([(core, full), (trial, empty)])
    assert code == 0 and report.startswith("Decision: PASSED")
    assert "top 10: 1/1 · top 3 (best answer): 1/1" in report
    assert (
        "| q | ✓ 1. o/right | 1. | github-search | hn | hn |" in report
        and "| d | ✗ missed |" in report
    )
    assert (
        gold_queries.measurement_report([(core, missing)])[1] == 2
    )  # no answer, a source is missing
    report, code = gold_queries.measurement_report([(core, missing), (core | {"text": "r"}, empty)])
    assert code == 1 and "FAILED (not passed: q; r)" in report


def test_model_summary_tells_the_real_state():
    summary = gold_queries.model_summary
    failed = {"model_state": ModelState("failed", "codex did not run")}
    assert summary([failed, failed, {"model": ""}], True).startswith("Model: on BUT NEVER")
    mixed = summary([failed, {"model_state": ModelState("answered")}, {"model": ""}], True)
    assert mixed == "Model: on; 1 sentences used it, 1 sentences failed (codex did not run)"
    assert summary([failed], False) == "Model: off"


def _result(names, unavailable=None):
    candidates = [factories.candidate(a, url="", sources=["hn"]) for a in names]
    return factories.result(*candidates, sources_checked=["hn"], unavailable=unavailable or {})


def test_top_10_and_top_3_limits():
    names = [f"x/a{i}" for i in range(1, 13)]
    assert (
        gold_queries.evaluate({"text": "q", "accepted": ["x/a10"]}, _result(names))[0] == "passed"
    )
    assert (
        gold_queries.evaluate({"text": "q", "accepted": ["x/a11"]}, _result(names))[0] == "missed"
    )
    assert gold_queries.evaluate({"text": "q", "accepted": ["x/a3"]}, _result(names))[1] is True
    assert gold_queries.evaluate({"text": "q", "accepted": ["x/a4"]}, _result(names))[1] is False


def test_best_answer_ignores_case_and_a_candidate_note_is_not_unmeasured():
    state, top3, row = gold_queries.evaluate(
        {"text": "q", "accepted": ["X/A2"]},
        _result(["x/a1", "x/a2"], {Side("repos", "x/a1"): "404"}),
    )
    assert (state, top3, row[2], row[3]) == ("passed", True, "2.", "hn")
    absent = _result(["x/a1"], {Side("repos", "x/a1"): "404"})
    assert gold_queries.evaluate({"text": "q", "accepted": ["o/b"]}, absent)[0] == "missed"
    assert (
        gold_queries.evaluate(
            {"text": "q", "accepted": ["o/b"]}, absent | {"unavailable": {"hn": "x"}}
        )[0]
        == "unmeasured"
    )


def test_top_3_looks_only_at_the_best_answer_top_10_at_any_accepted():
    """Top 3 checks only the best answer (the first accepted name); top 10 checks any."""
    result = _result(["o/other", "x/a", "x/b", "o/best"])
    state, top3, _ = gold_queries.evaluate({"text": "q", "accepted": ["o/best", "o/other"]}, result)
    assert (state, top3) == ("passed", False)


def test_no_core_queries_fails():
    trial = {"text": "d", "accepted": ["o/a"], "core": False}
    assert gold_queries.measurement_report([(trial, _result(["o/a"]))])[1] == 1
