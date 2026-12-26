"""Which form a search prints: list (terminal), table (pipe, `--table`) or JSON; and its colour."""

import json

import pytest

from builtalready.cli import find, options
from builtalready.core.candidate_rows import empty_candidate
from tests import factories

RESULT = {
    "query": "q",
    "registry_matches": [],
    "candidates": [empty_candidate("o/a", "https://github.com/o/a")],
    "sources_checked": ["hn"],
    "unavailable": {},
    "neighbors": [],
    "model": "",
}


@pytest.fixture
def printed(monkeypatch, capsys):
    def run(*flags, terminal=True, **changes):
        monkeypatch.setattr(find.sys.stdout, "isatty", lambda: terminal)
        find._print([RESULT | changes], options.build_parser().parse_args(["q", *flags]))
        return capsys.readouterr().out

    monkeypatch.setenv("NO_COLOR", "1")
    return run


def test_a_terminal_gets_the_list_everything_else_what_it_got_before(printed):
    table = find.table(RESULT) + "\n"
    assert " 1  o/a  stars ?" in printed()
    assert printed(terminal=False) == printed("--table") == table
    assert json.loads(printed("--json"))["query"] == "q"


def test_an_incomplete_list_ends_with_exit_code_3(printed):
    with pytest.raises(SystemExit) as exit_info:
        printed(unavailable={"github-search": "502"})
    assert exit_info.value.code == find.INCOMPLETE_EXIT


def test_table_and_json_exclude_each_other():
    with pytest.raises(SystemExit) as exit_info:
        options.build_parser().parse_args(["q", "--json", "--table"])
    assert exit_info.value.code == 2


@pytest.mark.parametrize(
    ("platform", "variables", "colour"),
    [
        ("linux", {}, True),
        ("linux", {"NO_COLOR": "1"}, False),
        ("linux", {"TERM": "dumb"}, False),
        ("win32", {}, False),
        ("win32", {"WT_SESSION": "x"}, True),
    ],
)
def test_colour_and_width_follow_the_terminal(monkeypatch, platform, variables, colour):
    for name in ("NO_COLOR", "TERM", "WT_SESSION"):
        monkeypatch.delenv(name, raising=False)
    for name, value in ({"COLUMNS": "300"} | variables).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(find.sys, "platform", platform)
    assert find._screen() == (find.WIDEST, colour)


def _forms():
    """Every option that chooses a form (a new one is tested without a change here), and none."""
    groups = options.build_parser()._mutually_exclusive_groups
    names = [
        [flag for action in group._group_actions for flag in action.option_strings]
        for group in groups
    ]
    return [[], *([flag] for flag in next(group for group in names if "--json" in group))]


@pytest.mark.parametrize("terminal", [True, False])
@pytest.mark.parametrize("form", _forms())
def test_every_form_is_clean_complete_and_says_why_it_is_incomplete(
    monkeypatch, capsys, form, terminal
):
    """The rules of docs/architecture.md, "Adding a command or an output format"."""
    hostile = "tool\x1b]52;c;eA==\x07\u202e\x9b31m"
    rows = [
        factories.candidate(f"o/a{i}", description=hostile, sources=[hostile], license=hostile)
        for i in range(40)
    ]
    found = factories.result(*rows, unavailable={"github-search": f"broken pipe{hostile}"})
    monkeypatch.setattr(find.sys.stdout, "isatty", lambda: terminal)
    monkeypatch.setenv("NO_COLOR", "1")
    with pytest.raises(SystemExit) as exit_info:
        find._print([found], options.build_parser().parse_args(["q", *form, "--all"]))
    printed = capsys.readouterr().out
    assert exit_info.value.code == find.INCOMPLETE_EXIT and "broken pipe" in printed
    assert all(char == "\n" or char.isprintable() or char == "\u00a0" for char in printed)
    assert all(f"o/a{i}" in printed for i in range(40))
