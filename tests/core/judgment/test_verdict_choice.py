"""Which verdict the judge's answers give, and the order of the judged candidates (pure)."""

from datetime import date

import pytest

from builtalready.core.judgment import judged_order, judging, summary, verdict
from builtalready.core.need import spec_rules
from builtalready.core.result import ModelState
from tests import factories

SPEC = spec_rules.merge(
    {
        "job": "Lint markdown.",
        "form": {"value": "cli", "origin": "assumed"},
        "must": [{"text": "lint markdown", "origin": "stated"}],
        "must_not": [{"text": "Node.js", "origin": "stated"}, {"text": "GUI", "origin": "assumed"}],
        "anchors": ["DavidAnson/markdownlint"],
    },
    None,
)
CONDITION = [
    judging.job_condition(SPEC, "sentence", job_assumed=False),
    *spec_rules.conditions(SPEC),
]
# C1 job (stated), C2 lint (stated), C3 cli (assumed), C4 no Node.js (stated), C5 no GUI (assumed)

TODAY = date(2026, 12, 17)


def apply_answer(result, pool, conditions, answer):
    """The judge's answer through the same steps as in `llm/judge.py`, without a second look."""
    judgment = verdict.judge_all(pool, conditions, answer.data)
    broken = verdict.coverage(result, len(judgment[0]), len(pool), answer)
    return verdict.conclude(result, verdict.Context(pool, conditions, TODAY), judgment, broken)


def candidate(name, description="", readme="", stars=99999):
    return factories.candidate(name, description=description, judge_readme=readme, stars=stars)


def check(c, s, q):
    return {"c": c, "s": s, "q": q}


def _d(*states):
    return dict(enumerate(states, 1))


def test_stated_musts_decide_use_assumed_ones_do_not():
    u, m, v = "unknown", "met", "violated"
    # stated exclusion (Node.js) violated
    assert judging.label(CONDITION, _d(m, m, m, v, u)) == ("eliminated", 3)
    assert judging.label(CONDITION, _d(m, m, u, u, u)) == ("fit", 2)  # assumed cli unknown
    assert judging.label(CONDITION, _d(m, u, m, u, u)) == ("job_proven", 2)  # stated lint unknown
    assert judging.label(CONDITION, _d(m, m, v, u, v)) == ("fit", 2)  # only assumptions violated
    assert judging.label(CONDITION, _d(u, m, u, u, v)) == ("assumption_violated", 1)
    assert judging.label(CONDITION, _d(u, m, u, m, m)) == ("partial", 1)
    assert judging.label(CONDITION, _d(u, u, u, u, u)) == ("unknown", 0)
    # job violated: a different kind of tool, demoted
    assert judging.label(CONDITION, _d(v, u, u, u, u))[0] == "assumption_violated"
    names = ["e", "v", "b", "u", "d", "k", "i"]
    labels = {
        "e": "eliminated",
        "v": "assumption_violated",
        "b": "unknown",
        "u": "fit",
        "k": "partial",
        "i": "job_proven",
    }
    standing = {name: (label, 0) for name, label in labels.items()}
    in_order = judged_order.rank_all(
        [candidate(a) for a in names], standing, set(names) - {"d"}, TODAY
    )
    # d is outside the pool
    assert [a["name"] for a in in_order] == ["u", "i", "k", "b", "v", "d", "e"]


def _result(candidates, name_guess=None, answered=True, unavailable=None):
    return factories.result(
        *candidates,
        model_state=ModelState("answered" if answered else "off"),
        unavailable=unavailable or {},
        name_guesses=name_guess or {"given": [], "found": []},
    )


def _apply(result, items, unreadable=(0, 0, 0)):
    h = judging.numbered(judging.pool(result["candidates"]))
    identity = {a["name"]: i for i, a in h}
    data = {"items": [{"id": identity[name], "checks": c, "why": "w"} for name, c in items]}
    data["items"].append({"id": 39, "checks": [], "why": "made-up id"})
    return apply_answer(result, h, CONDITION, verdict.Answer(data, *unreadable))


TEXT = "a markdown linter cli"
IS = check(1, "met", "a markdown linter")
LINT = check(2, "met", "a markdown linter")
WHOLE = f"{TEXT} that works without Node.js"
NO_NODE = check(4, "met", "works without Node.js")


def _line(judge):
    return " · ".join(filter(None, [*summary.summary_lines(judge), summary.coverage_line(judge)]))


def test_use_needs_the_job_and_every_stated_must_proven():
    s = _result([candidate("o/a", WHOLE), candidate("o/b", "other thing entirely")])
    h = _apply(s, [("o/a", [IS, LINT, NO_NODE]), ("o/b", [])])
    assert h["verdict"] == "use" and s["candidates"][0]["name"] == "o/a"
    assert h["details"]["verify"] == []
    assert h["labels"] == {"o/a": "fit", "o/b": "unknown"}
    assert summary.summary_lines(h)[0] == "Verdict: USE o/a"


def test_verify_names_the_candidate_and_unknown_stated_musts():
    """Review finding (made-up data): a single candidate with a proven job but an unknown stated
    must used to give "use"."""
    s = _result([candidate("o/a", TEXT), candidate("o/b", TEXT)])
    h = _apply(s, [("o/a", [IS]), ("o/b", [])])
    assert h["verdict"] == "verify"
    assert h["details"] == {
        "candidate": "o/a",
        "proven": ["Lint markdown."],
        "violated": [],
        "unknown": ["lint markdown", "is a command-line tool", "not: Node.js", "not: GUI"],
        "verify": ["lint markdown", "not: Node.js"],
        "exclusions_unknown": ["not: Node.js"],
        "full_readme": False,
    }
    assert "CANDIDATE FOUND, VERIFY: o/a: lint markdown" in _line(h)
    violation = [IS, LINT, check(4, "violated", "linter cli for Node.js")]  # stated violated
    node = candidate("o/a", TEXT + " for Node.js")
    assert _apply(_result([node]), [("o/a", violation)])["verdict"] != "use"
    assert _apply(_result([candidate("o/a", TEXT)]), [("o/a", [LINT])])["verdict"] == "partial"


def test_no_strong_candidate_with_sound_coverage_gives_useful_counts():
    candidates = [candidate(f"o/k{i}", "image resizer tool") for i in range(7)]
    s = _result([*candidates, *[candidate(f"o/z{i}") for i in range(30)]])
    h = _apply(s, [(a["name"], []) for _, a in judging.numbered(judging.pool(s["candidates"]))])
    assert h["verdict"] == "no-strong-candidate" and h["reason"] == []
    k = h["coverage"]
    counts = (k["judged"], k["unproven"], len(k["unproven_names"]), k["not_judged"])
    assert counts == (25, 25, 5, 12)
    assert "NO STRONG CANDIDATE (judged 25, unproven 25: " in _line(h)


def test_no_strong_candidate_counts_unproven_and_eliminated_apart():
    node = "markdown linter for Node.js"
    s = _result(
        [candidate("o/e1", node), candidate("o/e2", node), candidate("o/b", "image resizer tool")]
    )
    violation = [check(4, "violated", "linter for node.js")]
    h = _apply(s, [("o/e1", violation), ("o/e2", violation), ("o/b", [])])
    assert h["verdict"] == "no-strong-candidate"
    assert (h["coverage"]["unproven"], h["coverage"]["unproven_names"]) == (1, ["o/b"])
    line = _line(h)
    assert "(judged 3, unproven 1: o/b; eliminated 2; not judged 0)" in line


def test_inconclusive_only_when_coverage_is_broken_one_gap_does_not_break_it():
    single = [("o/a", [check(1, "violated", "a markdown linter")])]
    cases = (
        (_result([candidate("o/a", TEXT)], unavailable={"npm": "429"}), (0, 0, 0)),
        (_result([candidate("o/a", TEXT)], answered=False), (0, 0, 0)),
        (_result([candidate("o/a", TEXT)]), (1, 0, 0)),
        (_result([candidate("o/a", TEXT), candidate("o/b")]), (0, 0, 0)),
    )
    for s, unreadable in cases:
        h = _apply(s, single, unreadable)
        assert h["verdict"] == "inconclusive" and h["reason"], h
    five = [candidate(f"o/{i}", TEXT) for i in range(5)]
    everything = [(a["name"], []) for a in five]
    score = {"deps.dev": "502", "ecosyste.ms": "x"}  # scoring sources are not coverage
    second = _result([candidate(f"o/{i}", TEXT) for i in range(5)])
    for s, unreadable in ((_result(list(five), unavailable=score), (0, 0, 0)), (second, (0, 1, 1))):
        # 1/6 unreadable < 20%; one unproven candidate does not break coverage either
        h = _apply(s, everything, unreadable)
        assert h["verdict"] == "no-strong-candidate", h
    h = _apply(_result([candidate(f"o/{i}", TEXT) for i in range(5)]), everything, (1, 1, 1))  # 2/6
    assert h["verdict"] == "inconclusive" and "unreadable: 2/6" in h["reason"][0]


def test_unreadable_ratio_breaks_coverage_at_twenty_percent():
    s = _result([candidate("o/a", TEXT)])
    cases = (((5, 0, 0), True), ((4, 0, 0), False), ((4, 1, 0), True), ((4, 1, 1), False))
    for unreadable, broken in cases:
        answer = verdict.Answer({}, *unreadable)
        assert bool(verdict.coverage(s, 25, 25, answer)) is broken, unreadable


def test_eliminated_go_last_with_counts_and_over_budget_searches():
    s = _result(
        [candidate("o/node", "markdown linter for Node.js"), candidate("o/b", "a markdown linter")]
    )
    h = _apply(
        s,
        [
            ("o/node", [check(4, "violated", "linter for node.js")]),
            ("o/b", [check(2, "met", "a markdown linter")]),
        ],
    )
    assert [a["name"] for a in s["candidates"]] == ["o/b", "o/node"]
    assert h["counts"] == {"partial": 1, "eliminated": 1}
    assert s["candidates"][1]["judge"] == "eliminated: w"
    row = _line(h | {"over_budget": 4})
    assert row.startswith("Verdict: TAKE A PART OR FORK") and "\n" not in row
    assert "eliminated 1" in row
    assert "searches over budget 4" in row and "over budget" not in _line(h)
    assert _line({"verdict": None, "reason": "x"}) == "Verdict: none (x)"


def test_verify_line_says_when_the_full_readme_has_no_proof_either():
    """If the second look read the full README and found nothing, the user should know: "it does
    not say" differs from "not checked"."""
    h = {
        "verdict": "verify",
        "counts": {},
        "notes": [],
        "reason": [],
        "coverage": {
            "sources": 1,
            "candidate": 1,
            "pool": 1,
            "judged": 1,
            "conditions": 2,
            "unproven": 0,
            "unproven_names": [],
            "not_judged": 0,
        },
        "details": {
            "candidate": "o/x",
            "proven": [],
            "unknown": ["Matrix"],
            "violated": [],
            "verify": ["Matrix"],
            "exclusions_unknown": [],
            "full_readme": False,
        },
    }
    assert "full README" not in _line(h)
    h["details"]["full_readme"] = True
    assert "o/x: Matrix (no proof in the full README)" in _line(h)


def test_an_exclusion_that_no_text_mentions_is_to_verify():
    """The user said "without Node.js"; a "use" would sound as if somebody had looked."""
    s = _result([candidate("o/a", TEXT)])
    h = _apply(s, [("o/a", [IS, LINT])])
    assert h["verdict"] == "verify" and h["details"]["verify"] == ["not: Node.js"]
    lines = summary.summary_lines(h)
    assert lines[0].startswith("Verdict: CANDIDATE FOUND, VERIFY: o/a: not: Node.js")
    assert "- its text says nothing about: Node.js" in lines
    assert (
        "1 candidate proven for the job and every requirement, 1 with an exclusion open, "
        "1 without proof of what was assumed"
    ) in lines
    # a later fitting candidate may have an open exclusion too: the line says so
    h["details"]["exclusions_unknown"] = []
    assert "1 with an exclusion open" in _line(h) and "check yourself" not in _line(h)


def _tool(name, stars, **fields):
    made = candidate(name, "lint markdown", stars=stars)
    return made | {"license": "MIT", "last_push": "2026-12-01", "archived": False} | fields


def test_order_inside_the_labels():
    """Seen in real runs: nine stars and a complete README came before restic, and tools with most
    conditions proven came behind ones with none. A used tool that fits is never passed, and a
    famous tool with two open conditions passes nobody."""
    tools = [
        _tool("o/unused", 3),
        _tool("o/stale", 900, last_push="2021-01-01"),
        _tool("o/vague", 90_000),
        _tool("o/famous", 30_000),
        _tool("o/small", 60),
        _tool("o/fits", 40),
    ]
    standing = {"o/unused": ("fit", 0), "o/stale": ("fit", 0), "o/fits": ("fit", 0)}
    standing |= dict.fromkeys(("o/famous", "o/small"), ("job_proven", 1))
    standing |= {"o/vague": ("job_proven", 2)}
    ranked = judged_order.rank_all(tools, standing, {tool["name"] for tool in tools}, TODAY)
    assert [tool["name"] for tool in ranked] == [
        "o/fits", "o/famous", "o/unused", "o/stale", "o/small", "o/vague",
    ]  # fmt: skip


def test_a_barely_known_tool_that_fits_stands_behind_the_standard_one():
    tools = [_tool("o/tiny", 2, monthly_downloads=16), _tool("o/standard", 4000)]
    standing = {"o/tiny": ("fit", 0), "o/standard": ("job_proven", 1)}
    ranked = judged_order.rank_all(tools, standing, {tool["name"] for tool in tools}, TODAY)
    assert [tool["name"] for tool in ranked] == ["o/standard", "o/tiny"]


def test_among_equals_a_tool_for_the_whole_job_comes_before_one_for_a_part():
    """Seen in a real run: a PDF server stood second for a desktop tool, although the relevance
    check had said "part"."""
    matches = {"o/server": "part", "o/desktop": "yes", "o/old": None, "o/open": "yes"}
    tools = [_tool(name, 900) | {"match": match} for name, match in matches.items()]
    standing: dict[str, tuple[str, int]] = dict.fromkeys(matches, ("fit", 0))
    standing["o/open"] = ("job_proven", 1)
    ranked = judged_order.rank_all(tools, standing, {tool["name"] for tool in tools}, TODAY)
    assert [tool["name"] for tool in ranked] == ["o/desktop", "o/old", "o/server", "o/open"]


def test_a_tool_that_nobody_uses_is_never_a_plain_use():
    """builtalready once said "use" for a tool with one star: its README proved every condition."""
    conditions = [{"kind": "job", "text": "backup", "origin": "stated"}]
    for stars, expected in ((1, "verify"), (400, "use")):
        tools = [_tool("o/a", stars)]
        result = {
            "candidates": tools,
            "sources_checked": ["model"],
            "model_state": ModelState("answered"),
            "unavailable": {},
        }
        judgment = verdict.Judgment({"o/a": ("fit", 1)}, {"o/a": {1: "met"}})
        judge = verdict.conclude(
            result, verdict.Context([(1, tools[0])], conditions, TODAY), judgment, []
        )
        assert judge["verdict"] == expected
        assert judge["details"]["verify"] == ([verdict.UNTRIED] if stars == 1 else [])


def test_a_little_known_tool_whose_use_could_not_be_read_is_never_a_plain_use():
    """ecosyste.ms was down: nobody knows whether a tool with three stars is used."""
    conditions = [{"kind": "job", "text": "backup", "origin": "stated"}]
    for facts, expected in (
        ({"stars": 3}, "verify"),
        ({"stars": 40}, "use"),
        ({"stars": 3, "dependents": 9}, "use"),
        ({"stars": 3, "awesome": 1}, "use"),
    ):
        tool = _tool("o/a", 0) | {"usage_unread": True} | facts
        result = {
            "candidates": [tool],
            "sources_checked": ["model"],
            "model_state": ModelState("answered"),
            "unavailable": {},
        }
        judgment = verdict.Judgment({"o/a": ("fit", 1)}, {"o/a": {1: "met"}})
        judge = verdict.conclude(
            result, verdict.Context([(1, tool)], conditions, TODAY), judgment, []
        )
        assert judge["verdict"] == expected, facts
        wanted = [verdict.USE_UNREAD] if expected == "verify" else []
        assert judge["details"]["verify"] == wanted


def test_use_becomes_verify_when_only_neglected_tools_fit():
    tools = [_tool("o/unused", 3), _tool("o/famous", 30_000)]
    result = {
        "candidates": tools,
        "sources_checked": ["model"],
        "model_state": ModelState("answered"),
        "unavailable": {},
    }
    states = {"o/unused": {1: "met", 2: "met"}, "o/famous": {1: "met", 2: "unknown"}}
    labels = {"o/unused": ("fit", 2), "o/famous": ("job_proven", 1)}
    pool = list(enumerate(tools, 1))
    conditions = [{"kind": "job", "text": "backup", "origin": "stated"},
                  {"kind": "must", "text": "S3", "origin": "stated"}]  # fmt: skip
    judge = verdict.conclude(
        result, verdict.Context(pool, conditions, TODAY), verdict.Judgment(labels, states), []
    )
    assert judge["verdict"] == "verify" and judge["details"]["candidate"] == "o/famous"
    assert judge["details"]["fit_but_neglected"] == ["o/unused"]
    line = _line(judge)
    assert "VERIFY: o/famous: S3; proven for everything but neglected or unused: o/unused" in line


@pytest.mark.parametrize(("open_conditions", "first"), [(0, "o/big"), (1, "o/big"), (2, "o/small")])
def test_a_well_used_tool_with_at_most_one_open_condition_passes_a_neglected_fit(
    open_conditions, first
):
    small = factories.candidate("o/small", stars=3, last_push="2026-12-01")
    big = factories.candidate("o/big", stars=5000, last_push="2026-12-01")
    standing = {"o/small": ("fit", 0), "o/big": ("job_proven", open_conditions)}
    ranked = judged_order.rank_all([small, big], standing, {"o/small", "o/big"}, TODAY)
    assert ranked[0]["name"] == first


def test_the_judges_reason_is_shown_as_one_line_of_at_most_100_characters():
    made = candidate("o/a", TEXT)
    answer = {"items": [{"id": 1, "checks": [], "why": "too \n long " + "word " * 50}]}
    verdict.judge_all([(1, made)], CONDITION, answer)
    shown = made["judge"].split(": ", 1)[1]
    assert shown.startswith("too long word") and shown.endswith("word…") and len(shown) <= 100


def test_a_readme_that_was_read_in_part_carries_no_use():
    s = _result([candidate("o/a", TEXT) | {"full_readme": False}])
    h = _apply(s, [("o/a", [IS, LINT])])
    assert h["verdict"] == "verify" and verdict.READ_IN_PART in h["details"]["verify"]


def test_the_verdict_says_what_was_only_assumed_and_names_the_tool_with_every_point_proven():
    """The first tool is used far more; the second alone proves the assumed command line and says
    that it needs neither Node.js nor a GUI."""
    cli = check(3, "met", "command line tool")
    node, gui = check(4, "met", "Works without Node.js"), check(5, "met", "No GUI")
    full = f"{TEXT} A command line tool. Works without Node.js. No GUI."
    rows = [candidate("o/known", TEXT), candidate("o/whole", full, stars=300)]
    result = _result(rows)
    judge = _apply(result, [("o/known", [IS, LINT]), ("o/whole", [IS, LINT, cli, node, gui])])
    assert (judge["fit_with_open_assumption"], judge["all_proven"]) == (1, ["o/whole"])
    assert "assumed, not proven: " in rows[0]["judge"] and "open" not in rows[1]["judge"]
    if judge["details"]["candidate"] == "o/known":
        assert "Every stated condition proven: o/whole" in _line(judge)


@pytest.mark.parametrize(
    ("facts", "verdict_"),
    [
        ({"stars": 60, "created": "2026-12-12"}, "verify"),  # starred, nothing to try
        ({"stars": 20, "created": "2026-12-12", "packages": [{}]}, "verify"),
        ({"stars": 5, "monthly_downloads": 15_000, "dependents": 0}, "verify"),  # scripted
        ({"stars": 4000, "created": "2026-12-01", "last_release": "2026-12-10"}, "verify"),
        ({"stars": 60, "created": "2026-12-12", "listed_in": 2}, "use"),  # somebody names it
        ({"stars": 25, "created": "2026-05-12"}, "verify"),
        ({"stars": 5, "created": "2026-05-12", "monthly_downloads": 1}, "verify"),
        ({"stars": 5, "created": "2026-05-12", "dependents": 3}, "use"),
        ({"stars": 100, "created": "2026-05-12"}, "use"),
        ({"stars": 60, "created": "2026-05-12", "monthly_downloads": 1000}, "use"),
    ],
)
def test_a_new_tool_or_one_with_cheap_signs_is_only_to_verify(facts, verdict_):
    row = candidate("o/a", WHOLE) | facts
    judge = _apply(_result([row]), [("o/a", [IS, LINT, NO_NODE])])
    assert judge["verdict"] == verdict_, judge["details"]["verify"]


def test_an_old_release_is_a_risk_even_after_a_recent_push():
    row = candidate("o/a") | {"last_release": "2023-06-24", "last_push": "2026-12-01"}
    assert "last release 3 years ago" in verdict.risks(row, TODAY)
    assert not verdict.risks(row | {"last_release": "2025-06-24"}, TODAY)


def test_a_component_that_is_proven_optional_is_no_risk():
    readme = "## Requirements\n- PostgreSQL\n- Redis\n"
    met = {"condition": "not: requires Redis", "state": "met", "kind": "must_not"}
    said = verdict.risks(candidate("o/a", "x") | {"evidence": [met]}, TODAY, readme)
    assert "needs PostgreSQL" in said and "needs Redis" not in said


@pytest.mark.parametrize("why", ["tables from PDFs; pandas not mentioned", "tables from PDFs"])
def test_a_word_of_the_job_that_the_text_lacks_is_no_proof(why):
    """pdfplumber was "proven" for "into pandas" by "easily extract text and tables"."""
    spec = spec_rules.from_input({"job": "extract tables from PDF files into pandas"})
    conditions = [judging.job_condition(spec, "need", job_assumed=False)]
    rows = [
        factories.candidate(name, description=text, stars=9000, monthly_downloads=10**6)
        for name, text in (
            ("o/plumber", "easily extract text and tables from PDF files"),
            ("o/camelot", "extract tables from PDF files into pandas"),
        )
    ]
    whys = (why, "tables into pandas")
    items = [
        {"id": i, "checks": [check(1, "met", str(row["description"]))], "why": why}
        for (i, row), why in zip(judging.numbered(rows), whys, strict=True)
    ]
    result = factories.result(*rows, model_state=ModelState("answered"))
    judge = apply_answer(
        result, judging.numbered(rows), conditions, verdict.Answer({"items": items}, 0, 0, 0)
    )
    assert result["candidates"][0]["name"] == "o/camelot"
    assert (judge.get("labels") or {})["o/plumber"] == "job_proven"
    if "not mentioned" not in why:
        return  # alone, only the judge can say it
    alone = factories.result(rows[0], model_state=ModelState("answered"))
    answer = verdict.Answer({"items": items[:1]}, 0, 0, 0)
    judge = apply_answer(alone, judging.numbered(rows[:1]), conditions, answer)
    detail = judge.get("details")
    assert judge["verdict"] == "verify" and detail and not detail["proven"]
    assert "pandas" in detail["verify"][0] or "panda" in detail["verify"][0]


def test_a_tool_that_breaks_a_stated_condition_is_named_with_the_condition():
    rows = [candidate("o/a", TEXT), candidate("o/node", f"{TEXT} It requires Node.js.")]
    node = check(4, "violated", "requires Node.js")
    judge = _apply(_result(rows), [("o/a", [IS, LINT]), ("o/node", [IS, LINT, node])])
    assert len(judge["ruled_out"]) == 1
    assert judge["ruled_out"][0].startswith("o/node: breaks `not: ")


def test_a_readme_of_a_pre_release_carries_no_use_however_known_the_tool_is():
    text = f"The v4.0 series is provided as a pre-release. {TEXT}"
    judge = _apply(_result([candidate("o/a", text, stars=7000)]), [("o/a", [IS, LINT])])
    assert judge["verdict"] == "verify" and verdict.AHEAD in judge["details"]["verify"]
