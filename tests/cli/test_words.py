"""A need without quotes, and a word that is nearly a command."""

import pytest

from builtalready import __main__ as entry
from builtalready.cli import options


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


@pytest.mark.parametrize("argv", [["lychee"], ["staus page"], ["staus", "page"], ["status"], []])
def test_other_words_get_no_hint(argv):
    assert not entry.mistyped(argv)
