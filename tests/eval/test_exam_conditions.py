"""Conditions, verdicts and the oracle arm of the exam (made-up exam file, fake `scan`, offline).

Violating and near repositories are counted in the top 3. The verdict spread keeps questions with
a tool, without a tool and `note = "inconclusive"` apart. The oracle arm runs only for a question
with a `spec`; the spec is checked against the schema and goes through the caller's spec path."""

import pytest

from builtalready.core import candidate_rows
from builtalready.eval import exam, exam_file, rules
from builtalready.llm import expansion
from tests.conftest import stops

C1 = "I need a markdown linter that never needs any Node.js runtime at all"
C2 = "I need a tool that turns my thoughts into finished tax forms automatically"
C3 = "I need some helper that does several vague things around my documents"
EXAM = f"""
[[need]]
sentence = "{C1}"
accepted = ["o/right"]
violating = ["o/bad: needs Node.js"]
type = "negative"
spec = {{ job = "Lint markdown files.", must_not = ["Node.js"], form = "cli" }}

[[need]]
sentence = "{C2}"
accepted = []
expected = "none"
near = ["o/near: does not fill tax forms"]

[[need]]
sentence = "{C3}"
accepted = ["o/right"]
note = "inconclusive"
"""
VERDICT = {C1: "no-strong-candidate", C2: "partial", C3: None}  # C3: the judge failed


def fake_scan(calls):
    def scan(text, model):
        calls.append((text, model))
        oracle = isinstance(model, expansion.ModelPlan)
        names = {C1: ["o/bad", "o/right"], C2: ["o/near"], C3: ["o/right"]}[text]
        names = ["o/right"] if oracle else names
        verdict = "use" if oracle else VERDICT[text]
        label = {"o/RIGHT": "fit" if oracle else "unknown"}
        result = {
            "candidates": [candidate_rows.empty_candidate(a, "") for a in names],
            "sources_checked": ["hn"],
            "unavailable": {},
            "model": "",
        }
        return result | ({"judge": {"verdict": verdict, "labels": label}} if model else {})

    return scan


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILTALREADY_EXAM_HISTORY", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(exam, "_version", lambda: "abc1234")
    suggestion = {"queries": [], "names": []}
    monkeypatch.setattr(
        expansion,
        "suggest",
        lambda text, ask=None, fresh=False: expansion.Answer(suggestion, "", "codex", []),
    )
    (tmp_path / "s.toml").write_text(EXAM, encoding="utf-8")
    return tmp_path


def _row(output, mode):
    table = output.split("Conditions and verdicts:", 1)[1]
    return next(s for s in table.splitlines() if s.startswith(f"| {mode} |")).split(" | ")[1:]


def test_violation_near_verdict_spread_and_the_oracle_arm(env, capsys):
    calls = []
    exam.execute(env / "s.toml", fake_scan(calls))
    output = capsys.readouterr().out
    with_model = _row(output, "sentence-on")
    assert with_model == [
        "1/1",
        "1/1",
        "0 / 0 / 1 / 0 / 1",
        "unknown 1",
        "0 / 0 / 0 / 1",
        "0 / 1",
        "1",
        "- |",
    ]  # `partial` has its own column (tool exists / none)
    title, separator, row = output.split("Conditions and verdicts:\n\n", 1)[1].splitlines()[:3]
    assert title.count("|") == separator.count("|") == row.count("|") == 10  # 9 columns
    oracle = _row(output, "sentence-oracle")
    assert oracle[:4] == [
        "0/1",
        "0/0",
        "1 / 0 / 0 / 0 / 1",
        "fit 1",
    ]  # only the question with a spec
    assert _row(output, "sentence-off")[2:7] == [
        "0 / 0 / 0 / 0 / 0",
        "-",
        "0 / 0 / 0 / 0",
        "0 / 0",
        "0",
    ]
    ready = [m for _, m in calls if isinstance(m, expansion.ModelPlan)]
    given = ready[0].given or {}
    assert len(ready) == 1 and given["job"] == "Lint markdown files." and not ready[0].off
    assert given["must_not"] == [{"text": "Node.js", "origin": "stated"}]
    for hidden in ("o/bad", "needs Node.js", "o/near", "tax"):
        assert hidden not in output  # no text and no names are printed


def test_an_exam_without_specs_has_no_oracle_arm_and_no_conditions_table(env, capsys):
    (env / "d.toml").write_text(f'[[need]]\nsentence = "{C3}"\naccepted = ["o/right"]\n')
    empty = {"candidates": [], "sources_checked": ["hn"], "unavailable": {}, "model": ""}
    exam.execute(env / "d.toml", lambda _m, _a: empty)
    output = capsys.readouterr().out
    assert "sentence-oracle" not in output and "Conditions and verdicts" not in output
    assert rules.modes(True) == rules.modes(True, False)
    assert rules.ORACLE not in rules.modes(True) and rules.ORACLE not in rules.modes(False, True)


@pytest.mark.parametrize(
    "extra",
    [
        'violating = ["o/bad"]',
        'near = "o/x: y"',
        'note = "maybe"',
    ],
)
def test_a_malformed_field_is_rejected(env, capsys, extra):
    (env / "b.toml").write_text(f'[[need]]\nsentence = "{C3}"\naccepted = ["o/a"]\n{extra}\n')
    with stops(capsys, "malformed file"):
        exam.execute(env / "b.toml", fake_scan([]))


@pytest.mark.parametrize(
    "spec",
    [
        '{ unknown = "x" }',
        "{ must = [3] }",
        '"not a table"',
        "{ must = [" + ", ".join(f'"k{i}"' for i in range(9)) + "] }",
    ],
)
def test_one_malformed_spec_leaves_only_that_question_unmeasured_on_the_oracle_arm(
    env, capsys, spec
):
    """A single malformed `spec` does not fail the whole exam: that question is unmeasured on the
    oracle arm (exit 2)."""
    blocks = EXAM.split("[[need]]")  # C1 gets the broken spec, C3 a sound one
    c1 = "\n".join(s for s in blocks[1].splitlines() if not s.startswith("spec"))
    file = "[[need]]".join(
        [blocks[0], c1 + f"\nspec = {spec}\n", blocks[2], blocks[3] + 'spec = { job = "x" }\n']
    )
    (env / "k.toml").write_text(file, encoding="utf-8")
    calls = []
    with pytest.raises(SystemExit) as exit_info:
        exam.execute(env / "k.toml", fake_scan(calls))
    assert exit_info.value.code == 2
    output = capsys.readouterr()
    assert "| sentence-oracle |" in output.out and "1 unmeasured after a retry" in output.err
    assert (
        len([m for _, m in calls if isinstance(m, expansion.ModelPlan)]) == 1
    )  # the sound question was measured


def test_golden_layout_carries_the_extra_fields():
    s = exam_file.questions(
        {
            "query": [
                {
                    "kind": "short",
                    "text": "md lint",
                    "accepted": ["o/a"],
                    "violating": ["O/K: reason"],
                },
                {"kind": "sentence", "text": C1, "accepted": ["o/a"], "note": "inconclusive"},
            ]
        }
    )
    assert len(s) == 1 and s[0]["violating"] == ["o/k"] and s[0]["inconclusive"]


def test_web_arm_runs_only_with_the_switch_and_asks_for_web_with_the_same_suggestion(
    env, capsys, monkeypatch
):
    calls = []
    exam.execute(env / "s.toml", fake_scan(calls))
    assert "sentence-web" not in capsys.readouterr().out  # switch off: the same list of arms
    assert rules.modes(True, True) == rules.modes(True, True, False)
    monkeypatch.setenv("BUILTALREADY_EXAM_WEB", "1")
    calls.clear()
    exam.execute(env / "s.toml", fake_scan(calls))
    assert "| sentence-web |" in capsys.readouterr().out
    with_web = [m for _, m in calls if isinstance(m, expansion.ModelPlan) and m.web]
    assert len(with_web) == 3 and {m.web for m in with_web} == {"auto"}
    assert all(m.suggestion == {"queries": [], "names": []} and not m.off for m in with_web)


@pytest.mark.parametrize("name", ["BUILTALREADY_RELEVANCE", "BUILTALREADY_RESERVE"])
def test_runs_with_and_without_a_model_step_are_not_compared(env, monkeypatch, capsys, name):
    """`=0` leaves out the relevance check or the reserve family, so the ranking can differ."""
    monkeypatch.delenv(name, raising=False)
    exam.execute(env / "s.toml", fake_scan([]))
    monkeypatch.setenv(name, "0")
    capsys.readouterr()
    exam.execute(env / "s.toml", fake_scan([]))
    assert "ran under other conditions (experiment): not comparable" in capsys.readouterr().out


def test_runs_with_different_embedding_indexes_have_different_conditions(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILTALREADY_EMBEDDINGS", str(tmp_path))
    assert exam._conditions(exam.Settings())["embeddings"] == "off"
    (tmp_path / "p-0000.npz").write_bytes(b"one")
    first = exam._conditions(exam.Settings())["embeddings"]
    (tmp_path / "p-0000.npz").write_bytes(b"two")
    assert first["parts"] == 1 and exam._conditions(exam.Settings())["embeddings"] != first
