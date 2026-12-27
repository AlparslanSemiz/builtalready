"""Open points in the order of the judged tools: of two used tools that do the job, the one with
fewer conditions left to check comes first (pure)."""

from datetime import date

import pytest

from builtalready.core.judgment import evidence, judged_order, open_points, verdict
from tests import factories

CONDITIONS = [
    {"kind": kind, "text": text, "origin": "stated"}
    for kind, text in (("job", "linter"), ("must", "offline"), ("must", "fast"))
]
ONE_OPEN = {1: "met", 2: "met", 3: "unknown"}


def _order(states, disputed):
    """The names after the judge: `o/first` leads the list and has `states` and `disputed`,
    `o/second` has one open point."""
    used = {"stars": 5000, "license": "MIT", "last_push": "2026-12-01"}
    first = factories.candidate("o/first", disputed=disputed, **used)
    second = factories.candidate("o/second", **used)
    result = factories.result(first, second)
    context = verdict.Context([(1, first), (2, second)], CONDITIONS, date(2026, 12, 17))
    labels = dict.fromkeys(("o/first", "o/second"), ("job_proven", 1))
    verdict.conclude(
        result, context, verdict.Judgment(labels, {"o/first": states, "o/second": ONE_OPEN}), []
    )
    return [tool["name"] for tool in result["candidates"]]


@pytest.mark.parametrize(
    ("states", "disputed"),
    [
        pytest.param({2: "unknown"}, [], id="a must without proof"),
        pytest.param({2: evidence.CONFLICT}, [], id="a must that the README also denies"),
        pytest.param({}, [2], id="a must that the judge disputes"),
    ],
)
def test_each_kind_of_open_point_puts_a_tool_behind_one_with_fewer(states, disputed):
    assert _order(ONE_OPEN, []) == ["o/first", "o/second"]  # as many: the order stays
    assert _order(ONE_OPEN | states, disputed) == ["o/second", "o/first"]


def test_an_unknown_must_that_the_judge_disputes_is_one_open_point_not_two():
    assert _order(ONE_OPEN, [3]) == ["o/first", "o/second"]


def test_only_some_established_tools_pass_a_neglected_one_that_fits():
    """Three with one open condition; the others stay below the tool that does everything."""
    used = {"stars": 5000, "license": "MIT", "last_push": "2026-12-01"}
    count = judged_order.ESTABLISHED + 2
    ranked = [factories.candidate("o/unused", stars=1)]
    ranked += [factories.candidate(f"o/used{i}", **used) for i in range(count)]
    places = [(judged_order.RANK["fit"], 0, True)]
    places += [(judged_order.RANK["job_proven"], 0, False)] * count
    moved = judged_order._established_first(ranked, places, date(2026, 12, 17))
    assert moved.index(ranked[0]) == judged_order.ESTABLISHED


def test_an_eliminated_tool_is_last_even_behind_those_that_nobody_judged():
    """A renamed tool may no longer be found in the pool by its name."""
    tools = [factories.candidate("o/out"), factories.candidate("o/unasked")]
    ranked = judged_order.rank_all(tools, {"o/out": ("eliminated", 0)}, set(), date(2026, 12, 16))
    assert [tool["name"] for tool in ranked] == ["o/unasked", "o/out"]


def test_a_disputed_exclusion_without_proof_is_an_open_point_too():
    conditions = [*CONDITIONS, {"kind": "must_not", "text": "telemetry", "origin": "stated"}]
    tool = factories.candidate("o/a", disputed=[4])
    states = {1: "met", 2: "met", 3: "met", 4: "unknown"}
    judgment = verdict.Judgment({"o/a": ("job_proven", 2)}, {"o/a": states})
    assert verdict._standing([tool], conditions, judgment) == {"o/a": ("job_proven", 1)}


@pytest.mark.parametrize(
    ("why", "gap"),
    [
        ("Extracts tables from PDFs; pandas not mentioned", "panda"),
        ("Extracts tables; the text doesn't mention pandas", "panda"),
        ("Extracts tables; license not stated", ""),
        ("Extracts tables into pandas", ""),
    ],
)
def test_the_judges_own_doubt_about_the_job_counts(why, gap):
    found = open_points.job_gap("extract tables from PDF files into pandas", why)
    assert found.startswith(gap) and bool(found) is bool(gap)


def test_lists_do_not_carry_a_barely_used_tool_before_the_standard_one():
    """since-cutoff (9 stars, 4 lists) stood before griffe (25 million downloads a month)."""
    dates = {"license": "MIT", "last_push": "2026-12-01"}
    small = factories.candidate("o/small", stars=9, awesome=4, listed_in=4, **dates)
    known = factories.candidate("o/known", stars=713, monthly_downloads=25_000_000, **dates)
    standing = {"o/small": ("fit", 0), "o/known": ("job_proven", 1)}
    ranked = judged_order.rank_all(
        [small, known], standing, {"o/small", "o/known"}, date(2026, 12, 17)
    )
    assert [tool["name"] for tool in ranked] == ["o/known", "o/small"]


def test_a_tool_for_a_part_is_never_a_plain_use():
    used = {"stars": 5000, "license": "MIT", "last_push": "2026-12-01"}
    tool = factories.candidate("o/a", match="part", full_readme=True, **used)
    assert verdict._open_point(tool, date(2026, 12, 17)) == verdict.ONLY_A_PART
    tool["match"] = "yes"
    assert verdict._open_point(tool, date(2026, 12, 17)) != verdict.ONLY_A_PART
