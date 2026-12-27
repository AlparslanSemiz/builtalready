"""`builtalready check owner/name`: one tool, without a search for others."""

import json

import pytest

from builtalready import __main__
from builtalready.cli import check_tool
from builtalready.core.candidate_rows import empty_candidate


@pytest.fixture
def github(monkeypatch):
    """GitHub has `o/tool` and nothing else; nothing else is asked."""

    def refresh(result, names):
        if names != ["o/tool"]:
            result["candidates"] = []
        for row in result["candidates"]:
            row.update(stars=120, license="MIT", last_push="2026-12-01", description="A tool")

    monkeypatch.setattr(check_tool.find, "enable_speedups", lambda: None)
    monkeypatch.setattr(check_tool.enrich, "refresh", refresh)
    monkeypatch.setattr(
        check_tool, "_row", lambda name: empty_candidate(name, f"https://github.com/{name}")
    )
    monkeypatch.setattr(check_tool, "_add_facts", lambda result: None)


def test_the_facts_of_one_tool(github, capsys):
    check_tool.main(["https://github.com/o/tool/"])
    text = capsys.readouterr().out
    assert text.startswith('o/tool  https://github.com/o/tool\nsays of itself: "A tool"\n')
    assert "license    MIT" in text and "Conditions" not in text


def test_conditions_go_to_the_judge_and_a_failure_is_incomplete(github, monkeypatch, capsys):
    asked = []

    def evaluate(result, deep):
        asked.append((result["spec"]["job"], result["spec"]["must_not"][0]["text"], deep))
        raise OSError("no model")

    monkeypatch.setattr(check_tool.judge, "evaluate", evaluate)
    with pytest.raises(SystemExit) as stop:
        check_tool.main(["o/tool", "--must-not", "requires Redis", "--json"])
    assert asked == [(check_tool.JOB, "requires Redis", True)]
    data = json.loads(capsys.readouterr().out)
    assert stop.value.code == 3 and data["incomplete"]
    assert "the conditions were not checked" in data["incomplete_reasons"]


@pytest.mark.parametrize("name", ["o/none", "tool", "a/b/c"])
def test_an_unknown_repository_or_no_repository_ends_with_a_reason(
    github, capsys, name, monkeypatch
):
    monkeypatch.setattr(check_tool.named, "repositories_of", lambda _: {})
    with pytest.raises(SystemExit) as stop:
        check_tool.main([name])
    assert stop.value.code
    assert "o/none" in (said := capsys.readouterr().err) or "owner/name" in said


def test_a_need_that_starts_with_check_is_searched():
    assert __main__.route(["check", "links", "in", "markdown"])[1:] == (
        "main",
        ["check", "links", "in", "markdown"],
    )
    assert __main__.route(["check", "o/tool", "--json"])[0] == "builtalready.cli.check_tool"
    assert __main__.route(["check", "tool"])[0] == "builtalready.cli.check_tool"


def test_a_fork_and_a_new_name_are_said_first(github, monkeypatch, capsys):
    def refresh(result, names):
        result["candidates"][0].update(name="n/tool", stars=14, fork_of="big/tool")

    monkeypatch.setattr(check_tool.enrich, "refresh", refresh)
    check_tool.main(["o/tool"])
    before = capsys.readouterr().out.partition("In short")[0]
    assert "it is a fork of big/tool" in before and "you asked for o/tool" in before


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("https://github.com/o/a/issues?q=1", ("", "o/a")),
        ("git@github.com:o/a.git", ("", "o/a")),
        ("https://www.npmjs.com/package/@s/a/v/1.0.0", ("npm", "@s/a")),
        ("https://pypi.org/project/a/", ("PyPI", "a")),
        ("npm:a", ("npm", "a")),
        ("a/b/c", ("", "a/b/c")),
    ],
)
def test_any_address_at_hand_is_read(given, expected):
    assert check_tool._name_in(given) == expected


def test_a_package_name_leads_to_the_repository_that_it_names(monkeypatch, capsys):
    found = {"o/imagetools": "the source of the npm package"}
    monkeypatch.setattr(check_tool, "_repos_called", lambda _: [])
    monkeypatch.setattr(check_tool.named, "repositories_of", lambda _: found)
    assert check_tool._arguments(["vite-imagetools"]).name == "o/imagetools"
    assert "vite-imagetools is read as o/imagetools (the source" in capsys.readouterr().err
    found["p/other"] = "the source of the PyPI package"
    with pytest.raises(SystemExit):
        check_tool._arguments(["vite-imagetools"])
    said = capsys.readouterr().err
    assert "did you mean o/imagetools (the source of the npm package) or p/other" in said


def test_an_invalid_owner_is_no_other_project_of_the_same_name(github, monkeypatch, capsys):
    monkeypatch.setattr(check_tool, "_repos_called", lambda name: ["o/tool"])
    with pytest.raises(SystemExit) as stop:
        check_tool.main(["acme:x/tool"])
    said = capsys.readouterr()
    assert stop.value.code == 2 and said.out == ""
    assert "did you mean o/tool?" in said.err


def test_without_a_model_no_page_is_read_for_the_conditions(github, monkeypatch, capsys):
    read = []
    monkeypatch.setenv("BUILTALREADY_NO_MODEL", "1")
    monkeypatch.setattr(check_tool.judge, "read_readmes", lambda *given: read.append(given) or [])
    with pytest.raises(SystemExit) as stop:
        check_tool.main(["o/tool", "--must", "works without a database"])
    assert stop.value.code == 3 and read == []
    assert "BUILTALREADY_NO_MODEL" in capsys.readouterr().out


def test_a_named_registry_is_asked_and_no_repository_of_the_same_name(monkeypatch, capsys):
    """npm:react-dom was read as hot-loader/react-dom, with its command."""
    found = {"f/react": "the source of the npm package", "p/x": "the source of the PyPI package"}
    monkeypatch.setattr(check_tool, "_repos_called", lambda _: ["hot/react-dom"])
    monkeypatch.setattr(check_tool.named, "repositories_of", lambda _: dict(found))
    read = check_tool._arguments(["npm:react-dom"])
    assert (read.name, read.package) == ("f/react", "react-dom")
    assert check_tool._arguments(["https://pypi.org/project/react-dom"]).name == "p/x"
    bare = check_tool._arguments(["react-dom"])
    assert (bare.name, bare.package) == ("hot/react-dom", "react-dom")
    assert "f/react is the source of the npm package react-dom" in bare.read_as
    found.clear()
    alone = check_tool._arguments(["react-dom"])
    assert (alone.package, alone.read_as) == (
        "",
        "react-dom is read as hot/react-dom (a well-known repository)",
    )
    capsys.readouterr()


def test_the_json_says_which_repository_a_name_was_read_as(github, monkeypatch, capsys):
    monkeypatch.setattr(check_tool, "_repos_called", lambda _: ["o/tool"])
    monkeypatch.setattr(check_tool.named, "repositories_of", lambda _: {})
    check_tool.main(["tool", "--json"])
    hints = json.loads(capsys.readouterr().out)["hints"]
    assert hints[0].startswith("tool is read as o/tool")
