"""Pure rules of the exam (offline): both file layouts give the same questions; no-tool questions
and tiers; the message for a malformed or empty file holds no query text; an unmeasured question
leaves the denominator; runs with different experiment conditions are not compared."""

import pytest

from builtalready.core import candidate_rows
from builtalready.core.failures import Part, Side
from builtalready.core.result import ModelState, incomplete_reasons
from builtalready.eval import exam_file, rules
from builtalready.sources.local import needs
from tests import factories


def test_both_file_layouts_give_the_same_questions():
    need = {"need": [{"short": "k1", "sentence": "c1", "accepted": ["o/a"], "difficulty": "hard"}]}
    golden = {
        "query": [
            {"text": "k1", "kind": "short", "accepted": ["o/a"], "core": False},
            {"text": "c1", "kind": "sentence", "accepted": ["o/a"], "core": False},
            {"text": "k2", "kind": "short", "accepted": ["o/a"], "core": False},  # new question
        ]
    }
    expected = {
        "no": 1,
        "accepted": ["o/a"],
        "tier": None,
        "none": False,
        "short": "k1",
        "sentence": "c1",
    }
    assert exam_file.questions(need) == [expected | {"difficulty": "hard"}]
    both = exam_file.questions(golden)
    assert both[0] == expected | {"difficulty": None}
    assert both[1] == expected | {"no": 2, "difficulty": None, "short": "k2", "sentence": None}


def test_no_tool_question_keeps_its_tier():
    data = {"need": [{"sentence": "c", "accepted": [], "expected": "none", "tier": "under-500"}]}
    (question,) = exam_file.questions(data)
    assert (
        question["none"] is True and question["tier"] == "under-500" and question["accepted"] == []
    )


@pytest.mark.parametrize(
    "data",
    [
        {"need": [{"short": "HIDDEN QUERY", "accepted": []}]},
        {"need": [{"short": "HIDDEN QUERY", "accepted": ["o/a"], "expected": "none"}]},
        {"need": [{"short": "HIDDEN QUERY", "accepted": [], "expected": "HIDDEN"}]},
        {"need": [{"short": "HIDDEN QUERY", "accepted": "o/a"}]},
        {"need": [{"accepted": ["o/a"], "difficulty": "HIDDEN QUERY"}]},
        {"need": [{"short": "HIDDEN QUERY", "accepted": ["o/a"], "difficulty": [1]}]},
        {"need": [{"short": "HIDDEN QUERY", "accepted": ["o/a"], "tier": {"a": 1}}]},
        {"query": [{"text": "HIDDEN QUERY", "kind": "long", "accepted": ["o/a"]}]},
        {"a": [{"short": "x", "accepted": ["o/a"]}], "b": [{"short": "y", "accepted": ["o/a"]}]},
        {"query": []},
    ],
)
def test_malformed_or_empty_file_is_rejected_without_the_query_text(data):
    with pytest.raises(
        ValueError, match=r"^(question|row) \d|exactly one question|no questions"
    ) as error:
        exam_file.questions(data)
    assert "HIDDEN" not in str(error.value)


def _result(names, unavailable=None):
    candidates = [factories.candidate(a, url="", sources=["hn"]) for a in names]
    return factories.result(*candidates, sources_checked=["hn"], unavailable=unavailable or {})


def _question(no, accepted, absent=False):
    return {
        "no": no,
        "accepted": accepted,
        "difficulty": None,
        "tier": None,
        "none": absent,
        "short": "q",
        "sentence": None,
    }


def test_counts_leave_unmeasured_out_and_keep_no_tool_questions_apart():
    mode = "short-off"
    measurements = [
        rules.measurement(_question(1, ["o/a"]), mode, _result(["o/a"])),  # rank 1
        rules.measurement(
            _question(2, ["o/best", "o/b"]), mode, _result(["o/b", "x/1", "x/2", "o/best"])
        ),
        rules.measurement(_question(3, ["o/c"]), mode, _result([], {"hn": "403"})),  # unmeasured
        rules.measurement(_question(4, ["o/d"]), mode, _result(["x/1"])),  # missed
        rules.measurement(
            _question(5, [], absent=True), mode, _result(["x/1", "x/2", "x/3", "x/4"])
        ),
    ]
    s = rules.counts(measurements, [mode])[mode]
    assert (s["n"], s["unmeasured"], s["top10"], s["top3"]) == (4, 1, 2, 1)
    assert s["mrr"] == pytest.approx((1 + 1) / 3, abs=1e-4)  # 1/1 + 1/1, denominator 4 - 1
    assert s["none"] == {"n": 1, "shown": 3, "unmeasured": 0}
    hits = rules.hit_counts(measurements)[mode]
    assert hits == {"top10": [1, 2], "top3": [1], "unmeasured": [3]}


def _record(**condition):
    return {
        "conditions": {"model": True, "area": None, "catalog": "none"} | condition,
        "model": {"on": True, "used": 1, "failed": 0},
    }


def test_comparison_needs_equal_conditions_and_drops_model_arms_if_the_model_state_differs():
    now = _record()
    before = _record() | {
        "date": "t",
        "version": "c",
        "counts": {"short-off": {}, "sentence-on": {}, "sentence-names": {}},
    }
    assert rules.comparison(now, None) == (None, "Diff: no previous run of this exam")
    chunk, note = rules.comparison(now, before | {"conditions": _record(area="game")["conditions"]})
    assert chunk is None and "(area): not comparable" in note
    assert rules.comparison(now, {"counts": {}})[0] is None  # old record: no conditions
    chunk, note = rules.comparison(now, before | {"model": {"on": True, "used": 0}})
    assert set((chunk or {})["counts"]) == {"short-off"} and "arms with the model" in note
    same = rules.comparison(now, before)[0] or {}
    assert set(same["counts"]) == {"short-off", "sentence-on", "sentence-names"}


def test_paired_comparison_needs_both_runs_fully_measured():
    now = {"top10": [1, 2, 3], "top3": [1], "unmeasured": []}
    assert rules.paired(now, {"top10": [2, 4], "top3": [], "unmeasured": []}, "top10") == (1, 2)
    assert rules.paired(now, {"top10": [2], "top3": [], "unmeasured": [5]}, "top10") is None
    assert rules.paired(now | {"unmeasured": [5]}, now, "top3") is None
    assert rules.paired(now, None, "top3") is None


def _single_result(unavailable=None):
    return {
        "candidates": [candidate_rows.empty_candidate("o/a", "")],
        "unavailable": unavailable or {},
        "sources_checked": ["hn"],
        "model": "",
    }


def test_unmeasured_does_not_depend_on_the_hit_and_a_model_failure_hits_the_model_arms():
    """A question with a source outage is unmeasured even if it hit. A question where the model
    failed is unmeasured on the arms with the model and measured on the arm without it. Rates and
    MRR use the same fully measured set."""
    (question,) = exam_file.questions(
        {"need": [{"short": "k", "sentence": "c", "accepted": ["o/a"]}]}
    )
    interrupted = rules.measurement(
        question, "short-off", _single_result(unavailable={"github-search": "HTTP 503"})
    )
    assert (interrupted["status"], interrupted["top3"], interrupted["rank"]) == (
        "unmeasured",
        False,
        None,
    )
    failed = _single_result() | {"model_state": ModelState("failed", "codex 1")}
    for mode in ("sentence-on", "sentence-names", "sentence-query"):
        assert rules.measurement(question, mode, failed)["status"] == "unmeasured", mode
    assert rules.measurement(question, "sentence-off", failed)["status"] == "passed"
    full = rules.measurement(question | {"no": 2}, "short-off", _single_result())
    count = rules.counts([interrupted, full], ["short-off"])["short-off"]
    assert (count["unmeasured"], count["top10"], count["top3"], count["mrr"]) == (1, 1, 1, 1.0)
    assert rules.hit_counts([interrupted, full])["short-off"]["top3"] == [2]


SOURCE_NOTES = (
    Part("model-query", "http/2 client", "http/2 client"),
    Part("github-search", "1 variants", "http client"),
    "hn",
    "deps.dev",
    "me/my-list",  # a source of your own registry can have any name
)
SIDE_NOTES = (
    Side("repos", "o/a"),
    Side("deps.dev", "o/a"),
    Side("github-search", "cache"),
    needs.NOTE_KEY,
)


@pytest.mark.parametrize("remark", SOURCE_NOTES + SIDE_NOTES)
def test_exam_and_table_share_the_rule_for_missing_sources(remark):
    """The kind of a note is the type of its key, so a "/" in the name of a source or in the text
    of a model query does not turn it into a side note. The table (without
    candidates) and the exam count the same notes as missing."""
    (question,) = exam_file.questions(
        {"need": [{"short": "k", "sentence": "c", "accepted": ["o/a"]}]}
    )
    s = _single_result(unavailable={remark: "HTTP 502"})
    unmeasurable = rules.measurement(question, "short-off", s)["status"] == "unmeasured"
    assert (
        unmeasurable == bool(incomplete_reasons(s | {"candidates": []})) == (remark in SOURCE_NOTES)
    )


def test_model_arms_are_not_compared_if_different_questions_failed():
    """Same number of failures, different failed questions: no paired comparison of the arms with
    the model."""
    condition = dict.fromkeys(rules.CONDITION)
    before = {
        "conditions": condition,
        "counts": {"sentence-on": {}, "sentence-off": {}},
        "hit": {},
        "model": {"on": True, "used": 1, "failed": 1, "failed_questions": [1]},
    }
    now = before | {"model": before["model"] | {"failed_questions": [2]}}
    chunk, note = rules.comparison(now, before)
    assert chunk is not None and "are not comparable" in note
    assert list(chunk["counts"]) == ["sentence-off"]


def test_runs_with_different_suggestion_families_are_not_compared_old_records_count_as_codex():
    assert rules.family_condition({"codex": 20}) == {} and rules.family_condition({}) == {}
    assert rules.family_condition({"codex": 18, "claude": 2}) == {
        "suggestion_family": "claude+codex"
    }
    assert rules.family_condition({"claude": 3, "codex": 0}) == {"suggestion_family": "claude"}
    before = _record() | {"date": "t", "version": "c", "counts": {"sentence-on": {}}}  # old record
    assert rules.comparison(_record(), before)[0] is not None  # only Codex: compared
    chunk, note = rules.comparison(_record(suggestion_family="claude"), before)
    assert chunk is None and "(suggestion_family): not comparable" in note
    assert (
        rules.family_breakdown({"family": {"codex": 18, "claude": 2}})
        == " · family: claude 2, codex 18"
    )
    assert rules.family_breakdown({}) == ""
