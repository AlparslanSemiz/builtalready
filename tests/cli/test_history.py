"""The local history of searches and choices (a temporary file; nothing is sent)."""

import json

import pytest

from builtalready import __main__
from builtalready.cli import find, history
from builtalready.infra import jsonl
from builtalready.search import pipeline


@pytest.fixture
def file(tmp_path, monkeypatch):
    path = tmp_path / "history.jsonl"
    monkeypatch.setenv("BUILTALREADY_HISTORY", str(path))
    return path


def _result(query, *names, verdict=None):
    candidates = [{"name": name, "url": "", "sources": []} for name in names]
    judge = {"judge": {"verdict": verdict}} if verdict else {}
    return {"query": query, "candidates": candidates, "sources_checked": ["x"]} | judge


def test_a_choice_is_not_called_noted_while_the_history_is_off(monkeypatch, capsys):
    monkeypatch.setenv("BUILTALREADY_HISTORY", "/dev/null")
    history.chose(["o/x"])
    assert "nothing was noted" in capsys.readouterr().out


def test_a_search_is_noted_and_a_choice_counts_where_the_tool_stood(file, capsys):
    history.add_search(_result("a", "o/first", "o/second", verdict="use"), True, 61.4)
    history.add_search(_result("b", "o/x"), False, 9)
    history.chose(["O/Second", "--for", "login"])
    history.chose(["o/x"])
    history.chose(["none", "--for", "glue", "--why", "nothing fits"])
    history.chose(["o/elsewhere"])
    capsys.readouterr()
    history.show(["--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["summary"] == {
        "searches": 2, "deep": 1, "incomplete": 0, "verdicts": {"use": 1},
        "chosen": 3, "built_own": 1, "found_first": 1, "found_top": 2,
    }  # fmt: skip
    assert report["records"][0]["seconds"] == 61 and len(report["records"]) == 6
    history.show([])
    out = capsys.readouterr().out
    assert "a → o/first (use)" in out and "chose none (glue · nothing fits)" in out


def test_a_choice_counts_where_the_tool_stood_in_the_latest_search_before_it(file, capsys):
    for names in (["o/x", "o/y"], ["o/y", "o/x"]):
        history.add_search(_result("a", *names), False, 1)
    history.chose(["o/x"])
    history.add_search(_result("a", "o/x"), False, 1)  # after the choice
    capsys.readouterr()
    history.show(["--json"])
    summary = json.loads(capsys.readouterr().out)["summary"]
    assert (summary["found_first"], summary["found_top"]) == (0, 1)


@pytest.mark.parametrize(
    "name",
    ["two words", "../etc/passwd", "a..b", "@scope/a..b", "-rf", "@/x", "a" * 101, "x\x1b[2J"],
)
def test_a_choice_must_be_a_repository_a_package_or_none(file, capsys, name):
    with pytest.raises(SystemExit) as stop:
        history.chose([name, "--for", "x"] if not name.startswith("-") else ["--", name])
    error = capsys.readouterr().err
    assert stop.value.code == 2 and "package name" in error and "\x1b" not in error
    assert not file.exists()


def test_a_package_without_a_repository_can_be_noted(file, capsys):
    names = ["ruamel.yaml", "@scope/pkg", "python-stdnum", "golang.org/x/sync"]
    for name in names:
        history.chose([name])
    assert [json.loads(line)["chose"] for line in file.read_text().splitlines()] == names


def test_a_package_name_counts_where_the_search_listed_it(file, capsys):
    history.add_search(_result("yaml", "ruamel.yaml", "o/other"), False, 5)
    history.chose(["ruamel.yaml"])
    capsys.readouterr()
    history.show(["--json"])
    summary = json.loads(capsys.readouterr().out)["summary"]
    assert (summary["chosen"], summary["found_first"], summary["found_top"]) == (1, 1, 1)


def test_the_command_writes_the_history_and_an_unwritable_one_does_not_matter(
    file, monkeypatch, capsys, fixed_sources
):
    scanned = _result("markdown linter", "o/a") | {"unavailable": {}, "registry_matches": []}
    monkeypatch.setattr(pipeline, "scan", lambda *_, **__: scanned)
    find.main(["markdown linter", "--json"])
    assert json.loads(file.read_text())["top"] == ["o/a"]
    monkeypatch.setenv("BUILTALREADY_HISTORY", str(file / "below-a-file"))
    find.main(["markdown linter", "--json"])
    assert capsys.readouterr().out.count('"o/a"') == 2


def test_the_tail_keeps_a_record_that_starts_exactly_at_the_cut(file):
    file.write_text('{"n": 1}\n{"n": 2}\n{"n": 3}\n', encoding="utf-8", newline="\n")
    line = len('{"n": 1}\n')
    assert jsonl.tail(file, 2 * line) == [{"n": 2}, {"n": 3}]
    assert jsonl.tail(file, 2 * line - 1) == [{"n": 3}]  # one byte less cuts the second record
    assert len(jsonl.tail(file, 3 * line)) == 3


def test_no_character_of_a_note_loses_a_record(file, capsys):
    """A line separator inside a text, an argument with an invalid byte (a lone surrogate in
    Python) and a byte that is not UTF-8 in the file (a torn write) cost no other record."""
    history.add_search(_result("caf\udce9", "o/a"), False, 5)
    for why in ("a\u2028b", "a\u2029b", "a\x85b", "caf\udce9"):
        history.chose(["o/a", "--why", why])
    assert len(jsonl.tail(file, 10_000)) == 5  # what the reminder reads
    with file.open("ab") as out:
        out.write(b'{"chose": "torn\xe2\n')
    history.chose(["o/a"])
    capsys.readouterr()
    history.show(["--json"])
    report = json.loads(capsys.readouterr().out)
    assert (report["summary"]["searches"], report["summary"]["chosen"]) == (1, 5)
    assert [record.get("why") for record in report["records"][1:4]] == [
        "a\u2028b", "a\u2029b", "a\x85b",
    ]  # fmt: skip


@pytest.mark.usefixtures("fixed_sources")
def test_a_query_with_an_invalid_byte_is_printed_and_noted_with_the_same_text(
    file, monkeypatch, capsys
):
    unknown = {"unavailable": {}, "registry_matches": []}
    monkeypatch.setattr(pipeline, "scan", lambda query, *_, **__: _result(query, "o/a") | unknown)
    for option in ([], ["--json"]):  # table, JSON
        __main__.main(["caf\udce9 linter", *option])
        assert "caf? linter" in capsys.readouterr().out
    assert {json.loads(line)["query"] for line in file.read_text().splitlines()} == {"caf? linter"}


def test_a_record_of_another_shape_is_skipped(file, capsys):
    history.add_search(_result("a", "o/first"), False, 5)
    good = file.read_text(encoding="utf-8")
    bad = [{"query": "no time"}, {"time": "2026-12-01", "chose": 7}, {"time": "2026-12-01"}]
    bad += [{"time": "2026-12-01", "query": "x", "top": top} for top in (3, [None])]
    file.write_text("\n".join(map(json.dumps, bad)) + "\n" + good, encoding="utf-8")
    history.show([])
    assert "searches: 1" in capsys.readouterr().out
    history.show(["--json"])
    assert len(json.loads(capsys.readouterr().out)["records"]) == 1


def test_the_newest_records_are_shown(file, capsys):
    for number in range(history.SHOWN + 1):
        history.add_search(_result(f"need {number:02}"), False, 1)
    history.show([])
    shown = capsys.readouterr().out
    assert "need 00" not in shown and f"need {history.SHOWN:02}" in shown
