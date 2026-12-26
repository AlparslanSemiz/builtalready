"""The exam command (offline, fake `scan` and model suggestion).

The default output and the history hold only numbers, digests and question numbers. A short query
is scanned once for both arms. With the model on, both baselines are measured. An unmeasured
measurement is retried once; if it stays unmeasured it leaves the denominator and the exit code is
2. The diff uses only the last run of the same exam under the same conditions. A broken, linked or
unwritable history does not block the result. A relative path is resolved against the working
directory."""

import hashlib
import json
import unicodedata

import pytest

from builtalready.cli import find
from builtalready.core import candidate_rows
from builtalready.core.failures import Side
from builtalready.eval import exam
from builtalready.infra import files
from builtalready.llm import expansion
from builtalready.search import pipeline
from builtalready.sources.local import catalog_names
from tests.conftest import stops

SENTENCE = "I need a secret tool that does many different useful things for me"
EXAM = f"""
[[need]]
short = "secretshort"
sentence = "{SENTENCE}"
accepted = ["owner/right"]
difficulty = "hard"
"""
HIDDEN = ("hidden", "secret", "owner/right", "model query")
SUGGESTION = {"queries": ["model query"], "names": ["right"]}


def fake_scan(found=(), model="", calls=None, broken=()):
    def scan(text, model_on):
        if calls is not None:
            calls.append((text, model_on))
        candidates = [candidate_rows.empty_candidate("x/y", "")]
        if text in found:
            candidates.append(candidate_rows.empty_candidate("owner/right", ""))
        unavailable = {"hn": "HTTP 502"} if text in broken else {}
        return {
            "candidates": candidates,
            "sources_checked": ["hn"],
            "unavailable": unavailable,
            "model": model if model_on else "",
        }

    return scan


@pytest.fixture
def env(tmp_path, monkeypatch):
    """History in a temporary directory, fixed commit, fake model suggestion and catalog resolution,
    exam file written."""
    monkeypatch.setenv("BUILTALREADY_EXAM_HISTORY", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(exam, "_version", lambda: "abc1234")
    monkeypatch.setattr(
        expansion,
        "suggest",
        lambda text, ask=None, fresh=False: expansion.Answer(SUGGESTION, "", "codex", []),
    )
    monkeypatch.setattr(
        catalog_names,
        "resolve_names",
        lambda names, groups, **_: [
            candidate_rows.empty_candidate(f"owner/{a}", "") for a in names
        ],
    )
    (tmp_path / "s.toml").write_text(EXAM, encoding="utf-8")
    return tmp_path


def row(output, mode):
    """Return the cells of an arm in the summary table (first matching line)."""
    found = next(s for s in output.splitlines() if s.startswith(f"| {mode} |"))
    return [h.strip() for h in found.strip("|").split("|")][1:]


def test_exam_prints_no_text_scans_short_once_runs_baselines_and_keeps_history_and_diff(
    env, capsys
):
    calls = []
    exam.execute(env / "s.toml", fake_scan({"secretshort"}, calls=calls))
    output = capsys.readouterr().out
    assert "no previous run of this exam" in output and "Model: on;" in output
    assert row(output, "short-off") == ["1/1 [0.21-1.00]", "1/1 [0.21-1.00]", "0.50", "0"]
    assert row(output, "sentence-on")[:2] == ["0/1 [0.00-0.79]"] * 2
    assert row(output, "sentence-names")[2] == "1.00"  # the name guess is at rank 1 (baseline)
    assert "| 1 | hard |  | 2* | 2* | - | - | 1* | - |" in output and not any(
        g in output for g in HIDDEN
    )
    assert calls == [
        ("secretshort", False),
        (SENTENCE, False),
        (SENTENCE, SUGGESTION),  # the product arm gets the same suggestion as the baselines
        ("model query", False),
    ]
    exam.execute(env / "s.toml", fake_scan({"secretshort", SENTENCE}), exam.Settings(details=True))
    output = capsys.readouterr().out
    assert row(output, "sentence-off")[0] == "1/1 [0.21-1.00] (+1)" and "secretshort" in output
    assert "| sentence-off | 0 / 1 (p=1.00) |" in output  # paired: hit only now
    history = (env / "history.jsonl").read_text(encoding="utf-8")
    assert len(history.splitlines()) == 2 and not any(g in history for g in HIDDEN)
    record = json.loads(history.splitlines()[0])
    assert record["model"] == {"on": True, "used": 0, "failed": 0, "failed_questions": []}
    assert (
        set(record["conditions"])
        == set(exam.rules.CONDITION) - {"suggestion_family"}  # only Codex: no field
        and record["conditions"]["catalog"] == "none"
        and record["conditions"]["hubs"] == "off"
    )
    assert record["hit"]["sentence-names"] == {"top10": [1], "top3": [1], "unmeasured": []}
    assert set(record["call"]) == {"https", "process", "model"} and record["retried"] == 0
    assert record["model_answer"] == {"fresh": 0, "cache": 1, "failed": 0, "family": {"codex": 1}}
    assert isinstance(record["duration_s"], float)


def test_runs_with_another_model_state_do_not_compare_the_model_arms(env, capsys, monkeypatch):
    """A question where the model failed is unmeasured on the arms with the model. The ids of the
    failed questions are in the record; if they differ, the arms with the model are not compared."""
    exam.execute(env / "s.toml", fake_scan(model="model (codex): 2 queries"))

    def failed(*_a, **_k):
        raise expansion.ModelUnavailable("codex missing")

    monkeypatch.setattr(expansion, "suggest", failed)
    with pytest.raises(SystemExit):  # the arms with the model are unmeasured: exit 2
        exam.execute(env / "s.toml", fake_scan(model="model (codex): 2 queries"))
    output = capsys.readouterr().out.split("Exam ")[2]
    assert "BUT NEVER AVAILABLE" in output and "arms with the model are not comparable" in output
    for mode in ("sentence-on", "sentence-names", "sentence-query"):
        assert row(output, mode)[0].startswith("0/(1-1)"), mode
    assert row(output, "sentence-off")[0] == "0/1 [0.00-0.79] (=)"
    records = [json.loads(s) for s in (env / "history.jsonl").read_text().splitlines()]
    assert [(k["model"]["failed"], k["model"]["failed_questions"]) for k in records] == [
        (0, []),
        (1, [1]),
    ]


def test_diff_uses_the_last_run_of_the_same_content_under_the_same_conditions(env, capsys):
    """The record of another exam does not mix in. The digest of the content counts, not the path.
    The last record counts, not the first. A run with another experiment condition (`--area`) is
    not compared."""
    (env / "b.toml").write_text(EXAM.replace("secretshort", "other"), encoding="utf-8")
    (env / "copy.toml").write_text(EXAM, encoding="utf-8")
    exam.execute(env / "s.toml", fake_scan())
    exam.execute(env / "b.toml", fake_scan({"other"}))
    assert capsys.readouterr().out.count("no previous run of this exam") == 2
    exam.execute(env / "copy.toml", fake_scan({"secretshort"}))
    assert row(capsys.readouterr().out, "short-off")[0].endswith("(+1)")
    exam.execute(env / "s.toml", fake_scan())
    assert row(capsys.readouterr().out, "short-off")[0].endswith("(-1)")
    exam.execute(env / "s.toml", fake_scan({"secretshort"}), exam.Settings(area="game"))
    output = capsys.readouterr().out
    assert "(area): not comparable" in output and "Paired" not in output
    assert row(output, "short-off")[0] == "1/1 [0.21-1.00]"


def test_unmeasured_is_retried_once_then_leaves_the_denominator_with_exit_code_2(env, capsys):
    trial = []

    def broken_once(text, model_on):
        trial.append(text)
        return fake_scan(broken=() if trial.count(text) > 1 else (text,))(text, model_on)

    exam.execute(env / "s.toml", broken_once, exam.Settings(model=False))
    output = capsys.readouterr().out
    assert row(output, "short-off")[3] == "0" and "retried: 2" in output
    with pytest.raises(SystemExit) as exit_info:
        exam.execute(env / "s.toml", fake_scan(broken=("secretshort",)), exam.Settings(model=False))
    output = capsys.readouterr()
    assert exit_info.value.code == 2 and "1 unmeasured after a retry" in output.err
    assert row(output.out, "short-off") == ["0/(1-1) [0.00-1.00] (not comparable)"] * 2 + [
        "0.00 (not comparable)",
        "1",
    ]
    assert "| 1 | hard |  | ? | - |" in output.out


def test_no_tool_question_stays_out_of_the_denominator_and_tiers_are_listed(env, capsys):
    absent = (
        '[[need]]\nshort = "nothing like it"\naccepted = []\nexpected = "none"\ntier = "no-tool"\n'
    )
    (env / "y.toml").write_text(EXAM + 'tier = "over-5k"\n' + absent, encoding="utf-8")
    exam.execute(env / "y.toml", fake_scan({"secretshort"}), exam.Settings(model=False))
    output = capsys.readouterr().out
    assert (
        row(output, "short-off")[0] == "1/1 [0.21-1.00]"
    )  # the no-tool question is not in the denominator
    assert (
        "No-tool questions (1; not part of the hit rate), "
        "candidates shown in the top 3: short-off 1/3" in output
    )
    assert "| over-5k | short-off | 1/1 [0.21-1.00] |" in output
    assert "| 2 |  | no-tool | none:1 |" in output


def test_relative_path_follows_the_working_directory_and_bad_files_are_rejected(
    env, monkeypatch, capsys
):
    monkeypatch.chdir(env)
    exam.execute(exam.Path("s.toml"), fake_scan(), exam.Settings(model=False))
    assert "Exam " in capsys.readouterr().out
    for content, message in (("query = []\n", "no questions"), (b"\xff", "malformed file")):
        path = env / "empty.toml"
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        with stops(capsys, message):
            exam.execute(exam.Path("empty.toml"), fake_scan())
    with stops(capsys, "cannot read"):
        exam.execute(exam.Path("missing.toml"), fake_scan())


def test_no_model_runs_only_the_arms_without_the_model(env, capsys):
    calls = []
    exam.execute(env / "s.toml", fake_scan(calls=calls), exam.Settings(model=False))
    output = capsys.readouterr().out
    assert {m for _, m in calls} == {False} and "short-off" in output
    assert not any(a in output for a in ("short-on", "sentence-on", "sentence-names"))


@pytest.mark.parametrize(
    "history", [b"\xff\xfe broken\n", b'{"exam": "DIGEST", "counts": {"x": 1}}\n{broken\n']
)
def test_a_broken_history_does_not_block_the_result(env, capsys, history):
    summary = hashlib.sha256(EXAM.encode()).hexdigest()[:16]
    (env / "history.jsonl").write_bytes(history.replace(b"DIGEST", summary.encode()))
    exam.execute(env / "s.toml", fake_scan())
    assert row(capsys.readouterr().out, "short-off")[0] == "0/1 [0.00-0.79]"


def test_a_history_symlink_is_not_followed_and_an_unwritable_history_is_a_note(
    env, monkeypatch, capsys
):
    target = env / "target.txt"
    target.write_text("untouched\n", encoding="utf-8")
    (env / "history.jsonl").symlink_to(target)
    exam.execute(env / "s.toml", fake_scan())
    assert "could not write the history" in capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == "untouched\n"
    monkeypatch.setenv("BUILTALREADY_EXAM_HISTORY", str(env))  # a directory
    exam.execute(env / "s.toml", fake_scan())
    output = capsys.readouterr().out
    assert (
        row(output, "short-off")[0] == "0/1 [0.00-0.79]" and "could not write the history" in output
    )


def test_a_linked_history_is_not_read_and_the_default_path_is_under_xdg(env, monkeypatch, capsys):
    exam.execute(env / "s.toml", fake_scan())
    (env / "real.jsonl").write_bytes((env / "history.jsonl").read_bytes())
    (env / "history.jsonl").unlink()
    (env / "history.jsonl").symlink_to(env / "real.jsonl")
    capsys.readouterr()
    exam.execute(env / "s.toml", fake_scan())
    assert "no previous run of this exam" in capsys.readouterr().out
    monkeypatch.delenv("BUILTALREADY_EXAM_HISTORY")
    monkeypatch.setenv("XDG_CACHE_HOME", str(env / "xdg"))
    assert exam.history_path() == env / "xdg" / "builtalready" / "exam-history.jsonl"


def test_version_of_a_checkout_names_the_commit_and_local_changes(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").touch()
    monkeypatch.setattr(exam, "DATA", tmp_path / "src" / "builtalready" / "data")

    def run(state):
        return lambda command, *_: "abc1234\n" if "rev-parse" in command else state

    monkeypatch.setattr(exam, "run", run(" M src/x.py\n"))
    assert exam._version().endswith("+abc1234-dirty")  # the private helper is tested directly
    monkeypatch.setattr(exam, "run", run(""))
    assert exam._version().endswith("+abc1234")
    monkeypatch.setattr(exam, "DATA", exam.Path("/opt/venv/site-packages/builtalready/data"))
    assert "+" not in exam._version()  # installed: never the commit of a surrounding repository


def test_command_flags_reach_the_settings_and_the_arm_model_state_reaches_scan(monkeypatch):
    """`builtalready --exam <file> [--no-model] [--fresh-model] [--area]`: the flags reach
    `Settings`, the model state of the arm reaches `scan` (fake `execute` and `scan`)."""
    taken, scanned = [], []
    monkeypatch.setattr(
        exam, "execute", lambda path, scan, settings: taken.append((scan, settings))
    )
    monkeypatch.setattr(
        pipeline, "scan", lambda _need, options, model: scanned.append((options.area, model))
    )
    for argv, expected in (
        (["--no-model"], exam.Settings(cache=True, model=False)),
        (
            ["--fresh-model", "--area", "game"],
            exam.Settings(cache=True, fresh_model=True, area="game"),
        ),
    ):
        find.main(["--exam", "s.toml", "--cache", *argv])
        scan, settings = taken.pop()
        assert settings == expected
        scan("q", False)
        assert scanned.pop() == (expected.area, False)


@pytest.mark.parametrize(
    "state",
    [
        (True, {}, 0),
        (False, {}, 1),
        (False, {"github-search": "HTTP 502"}, 2),
        (False, {Side("repos", "a/b"): "HTTP 404"}, 1),
    ],
)
def test_golden_exit_code_is_0_if_passed_1_if_missed_2_if_unmeasured(capsys, state):
    """`--golden` (`exam.golden`, the real golden set, fake `scan`): all core queries passed gives
    0, a miss gives 1, no miss but an unmeasured query gives 2. The failure of a candidate
    enrichment (a side note) does not make a query unmeasured."""
    found, unavailable, code = state
    accepted = {s["text"]: s["accepted"][0] for s in files.read_toml(exam.GOLDEN)["query"]}

    def scan(text, model):
        candidates = [candidate_rows.empty_candidate(accepted[text] if found else "x/y", "")]
        return {
            "candidates": candidates,
            "sources_checked": ["hn"],
            "unavailable": unavailable,
            "model": "",
        }

    with pytest.raises(SystemExit) as exit_info:
        exam.golden(scan, model=False)
    assert exit_info.value.code == code
    assert f"Decision: {('PASSED', 'FAILED', 'UNMEASURED')[code]}" in capsys.readouterr().out


def test_report_and_details_strip_escape_sequences_from_the_exam_file(env, capsys):
    """Tier, difficulty and text from the exam file (OSC 52, CSI, direction override) are cleaned
    in the default report and in `--details`."""
    bad = EXAM.replace(
        'difficulty = "hard"', 'difficulty = "z\\u202e"\ntier = "\\u001b]52;c;eA==\\u0007"'
    )
    (env / "k.toml").write_text(bad.replace("secretshort", "secret\\u009b short"), encoding="utf-8")
    exam.execute(env / "k.toml", fake_scan(), exam.Settings(details=True, model=False))
    output = capsys.readouterr().out
    assert (
        "]52;c;eA==" in output
        and "secret short" in output
        and not any(unicodedata.category(k) in {"Cc", "Cf"} for k in output.replace("\n", ""))
    )


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--exam", "s.toml", "--area", "nosuch"], "unknown area: nosuch"),
        (["--exam", "s.toml", "--deep"], "--exam does not take --deep"),
        (["--exam", "s.toml", "--golden"], "--exam does not take --golden"),
        (["--golden", "--area", "game"], "--golden does not take --area"),
        (["--golden", "--must", "MIT"], "--golden does not take --must"),
        (["--golden", "--json"], "--golden does not take --json"),
        (["need", "--exam", "s.toml"], "--exam does not take a need"),
    ],
)
def test_a_measurement_refuses_what_it_would_ignore(monkeypatch, capsys, argv, message):
    monkeypatch.setattr(exam, "execute", lambda *_: pytest.fail("measured"))
    monkeypatch.setattr(exam, "golden", lambda *_, **__: pytest.fail("measured"))
    with pytest.raises(SystemExit) as exit_info:
        find.main(argv)
    assert exit_info.value.code == 2 and message in capsys.readouterr().err


def test_every_unmeasured_text_is_forgotten_before_the_first_is_measured_again():
    """The arms share the scans of a text: forgetting one late would throw away a new scan."""
    calls = []

    class Meter:
        def forget(self, _text):
            calls.append("forget")

        def result(self, *_):
            calls.append("measure")
            return {
                "candidates": [],
                "sources_checked": ["hn"],
                "unavailable": {"hn": "HTTP 502"},
                "model": "",
            }

    question = {"short": "a", "sentence": "a b c", "accepted": ["o/a"], "none": False}
    questions = [question | {"no": number} for number in (1, 2)]
    _, again = exam.measure(questions, Meter(), ["short-off"])
    assert again == 2
    assert calls == ["measure"] * 2 + ["forget"] * 2 + ["measure"] * 2
