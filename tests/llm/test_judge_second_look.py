"""The judge's second look (`--deep`; no network, fake judge): full README, unknown conditions,
order before the judge, chunks, time box."""

import json
import re

import pytest

from builtalready.core.judgment import evidence, judging, verdict
from builtalready.core.need import spec_rules
from builtalready.infra.net import Unavailable
from builtalready.llm import claude_cli, expansion, judge, judge_calls, second_look
from builtalready.search import one_query
from builtalready.sources import extra_evidence
from tests import factories
from tests.llm.test_judge import ANSWER, judged, result

__all__ = ["judged"]  # fixture


def conditions(prompt):
    return json.loads(prompt.split("Conditions: ", 1)[1].split("\n<<<DATA", 1)[0])


def _fake_second(asked, fail_second=False):
    def ask(prompt):
        asked.append(prompt)
        data = json.loads(prompt.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        if '"text": "Lint markdown."' in prompt:  # first look: job proven, stated lint unknown
            first = [{"c": 1, "s": "met", "q": "a markdown linter"}]
            return {"items": [{"id": v["id"], "checks": first, "why": "by_stars"} for v in data]}
        if fail_second:
            raise expansion.ModelUnavailable("claude 1")
        assert '"text": "lint markdown"' in prompt  # only the unknown stated condition
        return {"items": [{"id": v["id"], "checks": [{"c": 1, "s": "met",
                           "q": "it can lint markdown deeply"}], "why": "second"}
                          for v in data if v["name"] == "o/good"]}  # fmt: skip

    return ask


def test_second_look_only_in_deep_asks_unknowns_with_the_full_readme(with_model, monkeypatch):
    long = (
        "# good\nA markdown linter.\n\n"
        + "filler text. " * 200
        + "\n\nIt can lint markdown deeply."
    )
    monkeypatch.setattr(
        one_query.remote_search,
        "read_github",
        lambda path, *a, **k: long if "o/good" in path else ("# node\nA markdown linter."),
    )
    asked = []
    s = result()
    judge.evaluate(s, _fake_second(asked))  # quick search: one call
    assert len(asked) == 1 and s["judge"]["verdict"] == "verify"
    asked.clear()
    s = result()
    judge.evaluate(s, _fake_second(asked), deep=True)
    assert "It can lint markdown deeply." in asked[-1]  # first look from cache
    assert s["judge"]["verdict"] == "verify" and s["candidates"][0]["name"] == "o/good"
    assert any(
        n.startswith("second look: 2 candidates, 1 conditions settled") for n in s["judge"]["notes"]
    )
    assert s["candidates"][0]["judge"].startswith(
        "fit (open: not: Node.js): second"
    )  # the note follows the second look
    assert s["judge"]["details"]["full_readme"] is True
    monkeypatch.setattr(
        one_query.remote_search, "read_github", lambda path, *a, **k: long + " v2"
    )  # cache miss
    s = result()
    judge.evaluate(s, _fake_second([], fail_second=True), deep=True)
    assert s["judge"]["verdict"] == "verify"
    assert any("second look failed" in n for n in s["judge"]["notes"])
    assert "second look" in s["judge"]["incomplete"]


def test_focused_readme_keeps_the_head_and_condition_paragraphs():
    from builtalready.core.judgment import judging

    short = "short text"
    assert judging.focused_text(short, {"matrix"}) == short
    long = "A" * 9000 + "\n\nunrelated " * 2000 + "\n\nsends to Matrix rooms\n\n" + "B" * 30000
    result_ = judging.focused_text(long, {"matrix"})
    assert len(result_) <= judging.FULL_README and result_.startswith("A" * 100)
    assert "sends to Matrix rooms" in result_ and "B" * 100 not in result_


def test_focused_readme_prefers_rare_words_and_reads_option_lists():
    """Seen in a real run: the README of a well-known link checker says "--offline" in the code
    block with its options; the common word "links" had filled the space before it."""
    common = "\n\n".join(
        f"Paragraph {i} about links and more links. " + "x" * 150 for i in range(200)
    )
    options = "```\n  --offline\n      Only check local files and block network requests\n```"
    text = f"# tool\n\n{common}\n\n{options}\n\nThe end."
    focused = judging.focused_text(text, {"links", "offline"})
    assert "block network requests" in focused and len(focused) <= judging.FULL_README


def test_second_look_asks_open_and_fit_candidates_without_order_keeps_proven(
    with_model, monkeypatch
):
    """The second look asks about candidates to verify and "fit" ones; as in the first look they
    go by id without order. A proven job stays; a proven condition contradicted later becomes a
    conflict (a "laws are out of scope" note once sat at the end of a README)."""
    from builtalready.core.judgment import judging

    spec = spec_rules.merge({"job": "Lint markdown.", "must": [
        {"text": "lint markdown", "origin": "stated"}, {"text": "fix files", "origin": "stated"}]},
        None)  # fmt: skip
    condition = [judging.job_condition(spec, "x", job_assumed=False), *spec_rules.conditions(spec)]
    names = ["o/z", "o/b", "o/fit", "o/a"]  # order: o/z first
    s = {"query": "x", "spec": spec, "candidates": [{"name": a} for a in names]}
    state = {"o/z": {1: "met", 2: "met", 3: "unknown"}, "o/b": {1: "met", 2: "unknown", 3: "met"},
             "o/fit": {1: "met", 2: "met", 3: "met"},
             "o/a": {1: "met", 2: "unknown", 3: "met"}}  # fmt: skip
    judgment = ({a: judging.label(condition, d) for a, d in state.items()}, state)
    readme = "It does not lint markdown or fix files at all, sadly."
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: readme)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        data = json.loads(prompt.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        violating = [{"c": c, "s": "violated", "q": "does not lint markdown or fix files"}
                 for c in (1, 2)]  # fmt: skip
        answers = {v["name"]: {"id": v["id"], "checks": violating, "why": "w"} for v in data}
        twice = answers["o/z"] | {"why": "again"}
        del answers["o/a"]  # no answer
        return {"items": [*answers.values(), twice]}

    (labels, states), note = second_look.run(s, condition, judgment, ask)
    assert note.endswith("unanswered 1") and "again" not in str(s["candidates"])
    data = json.loads(asked[0].split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
    expected = judging.numbered(judging.pool([{"name": a} for a in ("o/z", "o/b", "o/fit", "o/a")]))
    assert [(v["id"], v["name"]) for v in data] == [(i, a["name"]) for i, a in expected]
    assert states["o/b"][2] == "violated" and labels["o/b"][0] == "eliminated"  # was open
    assert states["o/z"][1] == "met"  # a proven job stays
    assert states["o/fit"][2] == evidence.CONFLICT  # proven condition: no "use", not eliminated
    assert labels["o/fit"][0] == "job_proven"
    month = verdict.details("o/fit", condition, states["o/fit"])
    assert month["verify"] == ["lint markdown (the rest of the README says the opposite)"]


def test_second_look_time_box_is_120_s(judged, monkeypatch):
    durations, original = [], judge_calls.asker

    def asker(family, model, seconds=None):
        durations.append(seconds)
        return _fake_second([])

    monkeypatch.setattr(judge_calls, "asker", asker)
    monkeypatch.setattr(
        one_query.remote_search, "read_github", lambda *a, **k: "# x\nA markdown linter."
    )
    judge.evaluate(result(), deep=True)
    assert durations == [None, second_look.TIMEOUT] and second_look.TIMEOUT == 120
    ran = []
    output = json.dumps({"type": "result", "structured_output": ANSWER, "num_turns": 1})
    monkeypatch.setattr(claude_cli, "execute", lambda _k, env: ran.append(env) or (0, output, ""))
    original("claude", "sonnet", second_look.TIMEOUT)("prompt")
    assert ran[-1].timeout == 120


def test_second_look_asks_a_fit_candidate_about_unknown_exclusions(with_model, monkeypatch):
    """The first look sees only the README's start; an exclusion at the end would leave the
    candidate "fit" and first. The second look finds the violation and eliminates it."""
    last = "# x\nA markdown linter.\n\n" + "filler text. " * 300 + "\n\nIt uses Node.js runtime."
    monkeypatch.setattr(judging, "CONDITIONS_README", 0)  # the first look reads only the start
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda path, *a, **k: last)

    def ask(prompt):
        data = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", prompt)[1])
        if "It uses Node.js runtime." not in prompt:  # first look: README start
            d = [{"c": c, "s": "met", "q": "a markdown linter"} for c in (1, 2)]
            return {"items": [{"id": v["id"], "checks": d, "why": "by_stars"} for v in data]}
        no = next(k["id"] for k in conditions(prompt) if k["text"] == "Node.js")
        d = [{"c": int(no[1:]), "s": "violated", "q": "it uses node.js runtime"}]
        return {"items": [{"id": v["id"], "checks": d, "why": "node"}
                          for v in data if v["name"] == "o/node"]}  # fmt: skip

    s = result()
    judge.evaluate(s, ask, deep=True)
    labels = s["judge"]["labels"]
    assert (
        labels == {"o/node": "eliminated", "o/good": "fit"}
        and s["candidates"][0]["name"] == "o/good"
    )


def test_second_look_brings_back_a_known_tool_with_short_readme_in_chunks(with_model, monkeypatch):
    """Seen in a real run: a known tool whose README starts short stayed "partial" behind
    lesser-known ones. The leading candidates (order before the judge) are asked with the full
    README; ten candidates make two chunks; a failing chunk is asked once more and does not drop
    the other."""
    last = "# x\nWelcome.\n\n" + "filler text. " * 300 + "\n\nIt is a markdown linter for everyone."
    monkeypatch.setattr(judging, "CONDITIONS_README", 0)  # the first look reads only the start
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda path, *a, **k: last)
    s = result()
    s["candidates"] = [
        {"name": f"o/d{i}", "url": "", "description": "x", "sources": ["hn"], "stars": 1}
        for i in range(12)
    ]
    seconds = []

    def ask(prompt):
        data = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", prompt)[1])
        if len(data[0]["readme"]) <= judging.README_MAX:  # first look: the intro says nothing
            return {"items": [{"id": v["id"], "checks": [], "why": "by_stars"} for v in data]}
        seconds.append({v["name"] for v in data})
        if "o/d0" not in seconds[-1]:
            raise expansion.ModelUnavailable("claude 1")
        d = [{"c": c, "s": "met", "q": "it is a markdown linter"} for c in (1, 2)]
        return {"items": [{"id": v["id"], "checks": d, "why": "last"} for v in data]}

    judge.evaluate(s, ask, deep=True)
    assert sorted(map(len, seconds)) == [second_look.CHUNK] * 3
    assert set().union(*seconds) == {f"o/d{i}" for i in range(second_look.CANDIDATES)}
    labels = s["judge"]["labels"]
    fits = {name for name, e in labels.items() if e == "fit"}
    assert fits == next(p for p in seconds if "o/d0" in p)
    assert any("unanswered 5" in n for n in s["judge"]["notes"])
    known = next(c for c in s["candidates"] if c["name"] == "o/d0")
    assert {e["quote"] for e in known["evidence"]} == {"it is a markdown linter"}


def test_the_second_look_reads_the_documentation_when_the_readme_names_no_features(
    with_model, monkeypatch
):
    """Seen in a real run: paperless-ngx (49,000 stars) was 15th, because its README leaves the
    features to the documentation; the first page of it is in the repository (docs/index.md)."""
    monkeypatch.setattr(
        one_query.remote_search, "read_github", lambda *_, **__: "# node\nA markdown linter."
    )
    pages = {"o/good": {"docs/index.md": "## Features\n\n- It can lint markdown deeply."}}
    monkeypatch.setattr(extra_evidence.github_files, "read_files", lambda *_: pages)
    s = result()
    judge.evaluate(s, _fake_second([]), deep=True)
    assert s["candidates"][0]["name"] == "o/good" and s["judge"]["verdict"] == "verify"
    assert "documentation" in {entry["source"] for entry in s["candidates"][0]["evidence"]}


def test_well_used_tools_get_the_second_look_first():
    conditions_ = [
        {"kind": "job", "text": "job", "origin": "stated"},
        {"kind": "must", "text": "must", "origin": "stated"},
    ]
    names = [f"o/small{i}" for i in range(12)] + ["o/known"]
    candidates = [{"name": name, "stars": 5000 if name == "o/known" else 1} for name in names]
    states = {name: {1: "met", 2: "unknown"} for name in names}
    labels: dict[str, tuple[str, int]] = dict.fromkeys(names, ("job_proven", 1))
    selected, asked = second_look._selection(candidates, conditions_, (labels, states))
    assert selected[0]["name"] == "o/known" and len(selected) == second_look.CANDIDATES
    assert asked == [2]


@pytest.mark.parametrize(
    ("looks", "expected"),
    [
        (("unknown", "unknown"), "met"),  # the topics prove it
        (("unknown", "violated"), "unknown"),  # the judge denies it after the whole README
        (("violated", "unknown"), "unknown"),  # the judge denied it in the first look
    ],
)
def test_topics_overrule_the_judge_of_neither_look(with_model, monkeypatch, looks, expected):
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: "Windows? Ha.")
    spec = spec_rules.from_input({"job": "link checker", "must": ["supports Windows"]})
    listed = [judging.job_condition(spec, "x", False), *spec_rules.conditions(spec)]
    tool = {"name": "o/x", "description": "A link checker.", "topics": ["windows", "support"]}

    def answer(state, asked):
        checks = [
            {"c": i, "s": "met", "q": "a link checker"}
            if condition["type"] == "job"
            else {"c": i, "s": state, "q": "no such text"}
            for i, condition in enumerate(asked, 1)
        ]
        return {"items": [{"id": 1, "checks": checks, "why": ""}]}

    first = answer(looks[0], [{"type": "job"}, {"type": "must"}])
    judgment = verdict.judge_all([(1, tool)], listed, first)
    found = {"query": "x", "spec": spec, "candidates": [tool]}
    (_, states), note = second_look.run(
        found, listed, judgment, lambda prompt: answer(looks[1], conditions(prompt))
    )
    assert note.startswith("second look: 1 candidates")
    assert states["o/x"][2] == expected


@pytest.mark.parametrize(
    ("second", "label"),
    [
        (("violated", "Windows users are out of luck"), "job_proven"),
        (("unknown", ""), "fit"),
        (("met", "Windows support is available"), "fit"),
    ],
)
def test_a_violation_that_the_second_look_cannot_prove_blocks_use(
    with_model, monkeypatch, second, label
):
    readme = (
        "Windows support is available for older releases. "
        "Windows users are out of luck with the current release."
    )
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: readme)
    spec = spec_rules.from_input({"job": "link checker", "must": ["supports Windows"]})
    listed = [judging.job_condition(spec, "x", False), *spec_rules.conditions(spec)]
    tool = {"name": "o/x", "description": "A link checker. Windows support is available."}
    job = {"c": 1, "s": "met", "q": "a link checker"}

    def answer(state, quote):
        checks = [job, {"c": 2, "s": state, "q": quote}]
        return {"items": [{"id": 1, "checks": checks, "why": ""}]}

    first = answer("met", "Windows support is available")
    judgment = verdict.judge_all([(1, tool)], listed, first)
    found = {"query": "x", "spec": spec, "candidates": [tool]}
    (labels, states), _ = second_look.run(found, listed, judgment, lambda _: answer(*second))
    assert (labels["o/x"][0], states["o/x"][2]) == (label, "met")


@pytest.mark.parametrize(
    ("second", "left"),
    [(("met", "Docker is not required"), []), (("unknown", ""), [2])],
)
def test_the_second_look_settles_a_dispute_only_with_proof(with_model, monkeypatch, second, left):
    readme = "Docker is not required."
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: readme)
    spec = spec_rules.from_input({"job": "link checker", "must_not": ["requires Docker"]})
    listed = [judging.job_condition(spec, "x", False), *spec_rules.conditions(spec)]
    tool = {"name": "o/x", "description": "A link checker."}
    said = [{"c": 1, "s": "met", "q": "a link checker"}, {"c": 2, "s": "violated", "q": "nowhere"}]
    first = {"items": [{"id": 1, "checks": said, "why": ""}]}
    judgment = verdict.judge_all([(1, tool)], listed, first)
    assert tool["disputed"] == [2] and judgment[0]["o/x"][0] == "job_proven"
    state, quote = second
    again = {"items": [{"id": 1, "checks": [{"c": 1, "s": state, "q": quote}], "why": ""}]}
    found = {"query": "x", "spec": spec, "candidates": [tool]}
    second_look.run(found, listed, judgment, lambda _: again)
    assert tool["disputed"] == left


def test_at_most_three_candidates_that_fit_are_read_again():
    conditions_ = [{"kind": "job", "text": "job", "origin": "stated"}]
    names = [f"o/fit{i}" for i in range(5)]
    candidates = [factories.candidate(name) for name in names]
    judgment = (dict.fromkeys(names, ("fit", 1)), {name: {1: "met"} for name in names})
    selected, _ = second_look._selection(candidates, conditions_, judgment)
    assert [row["name"] for row in selected] == names[:3]


def test_the_note_counts_only_the_conditions_that_the_second_look_proved(with_model, monkeypatch):
    spec = spec_rules.merge({"job": "Lint markdown."}, None)
    conditions_ = [judging.job_condition(spec, "x", job_assumed=False)]
    s = factories.result(factories.candidate("o/a"), spec=spec)
    judgment = ({"o/a": ("unknown", 0)}, {"o/a": {1: "unknown"}})
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: "Readme.")
    answer = {"items": [{"id": 1, "checks": [], "why": "w"}]}
    _, note = second_look.run(s, conditions_, judgment, lambda _prompt: answer)
    assert note.startswith("second look: 1 candidates, 0 conditions settled")


_NO_PROOF = {"checks": [], "why": ""}


def test_the_result_does_not_claim_a_readme_that_could_not_be_read(monkeypatch):
    def refused(*_, **__):
        raise Unavailable("403")

    monkeypatch.setattr(second_look.remote_search, "read_github", refused)
    monkeypatch.setattr(second_look.extra_evidence, "documentation", lambda *_: {})
    (read,) = second_look._with_full_text([factories.candidate("o/a", judge_readme="intro")], [])
    assert read["judge_readme"] == "intro" and read["full_readme"] is False
    every = [judging.job_condition({"job": "Lint."}, "lint", job_assumed=False)]
    judgment = verdict.Judgment({}, {"o/a": {1: "unknown"}})
    asked = second_look.Asked([1], every, every)
    second_look._take_answer(row := {"name": "o/a"}, (read, _NO_PROOF), asked, judgment)
    assert row["full_readme"] is False
