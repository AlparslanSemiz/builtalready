"""A need without quotes, and a word that is nearly a command."""

import sys

import pytest

from builtalready import __main__ as entry
from builtalready.cli import options
from tests.conftest import stops


def query(*argv):
    parser = options.build_parser()
    args = parser.parse_args(argv)
    options.join_words(parser, args)
    return args.query


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["csv", "diff", "viewer"], "csv diff viewer"),
        (["--json", "csv", "diff"], "csv diff"),
        (["csv", "diff", "--json"], "csv diff"),
        (["one  quoted need "], "one  quoted need "),
        (["one need", "--must", "x"], "one need"),
        (["--", "--json"], "--json"),
        (["--in-house", "x"], None),
        ([], None),
    ],
)
def test_several_words_are_one_need(argv, expected):
    assert query(*argv) == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["--job", "errors", "--must", "works", "with", "Sentry"],
        ["--must-not", "needs", "Kafka", "queue"],
        ["--in-house", "my", "own", "tool"],
        ["--exam", "e.toml", "more", "words"],
        ["csv", "--", "diff", "--fast"],
        ["a quoted need", "word"],
    ],
)
def test_words_that_may_belong_to_an_option_are_refused(argv, capsys):
    with pytest.raises(SystemExit) as exit_info:
        query(*argv)
    assert exit_info.value.code == 2 and "quotes" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "command"),
    [(["staus"], "status"), (["choose", "--json"], "chose"), (["setpu"], "setup")],
)
def test_a_word_that_is_nearly_a_command_is_named_and_still_searched(
    monkeypatch, capsys, argv, command
):
    searched = []
    monkeypatch.setattr("builtalready.cli.find.main", searched.append)
    entry.main(argv)
    line = f'searching for the name "{argv[0]}"; did you mean the command "{command}"?'
    assert line in capsys.readouterr().err and searched == [argv]


@pytest.mark.parametrize(
    "argv",
    [
        ["lychee"], ["staus page"], ["staus", "page"], ["status"], ["status", "page"],
        ["history", "viewer"], ["new", "markdown", "editor"], ["stats", "dashboard"],
        ["close", "window", "manager"], ["helm"], ["nest"], ["statsd"], ["find", "statsu"],
        ["help", "desk"], [],
    ],
)  # fmt: skip
def test_other_words_get_no_hint(argv):
    assert not entry.nearest(argv)


@pytest.fixture
def searched(monkeypatch):
    """The command lines that would be searched."""
    calls = []
    monkeypatch.setattr("builtalready.cli.find.main", calls.append)
    return calls


def at_a_terminal(monkeypatch):
    """Called in the test itself: `capsys` has new streams in every phase."""
    for stream in (sys.stdout, sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True, raising=False)


def test_a_mistyped_command_before_other_words_gets_a_hint_and_is_searched(
    monkeypatch, searched, capsys
):
    at_a_terminal(monkeypatch)
    entry.main(["chosse", "retry", "library"])
    assert 'did you mean the command "chose"?' in capsys.readouterr().err
    assert searched == [["chosse", "retry", "library"]]


def test_a_person_who_mistypes_a_command_is_asked_before_a_slow_search(
    monkeypatch, searched, capsys
):
    at_a_terminal(monkeypatch)
    with stops(capsys, "did you mean `builtalready status`?") as said:
        entry.main(["statsu"])
    assert "builtalready find statsu" in said["err"] and not searched
    entry.main(["find", "statsu"])
    assert searched == [["statsu"]]


@pytest.mark.parametrize(
    ("argv", "start"),
    [
        (["help"], 'usage: builtalready "<need>"'),
        (["help", "status"], "usage: builtalready status"),
        (["help", "exam"], "usage: builtalready exam <file>"),
        (["exam", "--help"], "usage: builtalready exam <file>"),
    ],
)
def test_help_is_a_command(searched, capsys, argv, start):
    with pytest.raises(SystemExit) as exit_info:
        entry.main(argv)
    assert not exit_info.value.code and capsys.readouterr().out.startswith(start) and not searched


def test_help_with_an_option_is_help(searched, capsys):
    with pytest.raises(SystemExit) as exit_info:
        entry.main(["help", "--json"])
    assert not exit_info.value.code and "usage:" in capsys.readouterr().out and not searched


def test_help_before_an_unknown_word_says_how_to_search(searched, capsys):
    with stops(capsys, 'builtalready "help desk"'):
        entry.main(["help", "desk"])
    entry.main(["help desk"])
    assert searched == [["help desk"]]


def test_the_golden_set_runs_through_the_command_whose_help_names_it():
    assert entry.route(["exam", "--golden"])[2] == ["--golden"]


def test_a_mistyped_help_topic_is_no_search(searched, capsys):
    with stops(capsys, "did you mean `builtalready help status`?"):
        entry.main(["help", "statsu"])
    with pytest.raises(SystemExit):
        entry.main(["statsu", "--help"])
    assert "searching for" not in capsys.readouterr().err and not searched
