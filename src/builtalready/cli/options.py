"""The `builtalready` command line: the parser and its help. Nothing of the search is imported here,
so that `--help`, `--version` and a wrong option answer at once (the other checks: `checks`)."""

import argparse
import importlib
import sys
from collections.abc import Sequence
from pathlib import Path

from builtalready.core.need import spec_rules
from builtalready.core.safe_text import sanitize
from builtalready.infra.command_line import Parser

USAGE = """builtalready "<need>" [options]
       builtalready <command> [options]"""
DESCRIPTION = """Find the existing open-source tool before you write your own.

examples:
  builtalready "markdown link checker"
  builtalready --deep "self-hosted uptime monitor, must not need Docker" --json

commands (`builtalready help <command>` explains one):
  setup              build or update the local data files
  status             show the data files and the access to GitHub and the model CLIs
  check owner/name   the facts about one tool you have in mind; --must: is it proven?
  find "<need>"      search, as without a command, also for a word that is a command
  chose <name>       note which tool you took, as the result names it (`none`: built yourself)
  history            your searches and choices; they stay on this machine
  news               new tools of the last days
  init [DIR]         put the skill and the session hooks into a project for Claude Code
  mcp                serve the search to agents over MCP (stdio)
  schema             print the JSON Schema of the --json output
  exam <file>        measure the hit rate on your own questions (docs/evaluation.md)"""
EPILOG = """With two or more search terms a model is asked too (Codex, then Claude). One term is a
name search without a model; general words and the language do not count, so "retry library for
python" is one term.
A query that is not in English needs the model, because the local dictionary is English.

exit codes: 0 complete
            1 no source could be scanned
            2 usage error
            3 incomplete result (the first line, or `incomplete_reasons` in the JSON, says why)
            130 interrupted (Ctrl-C)
            143 terminated (SIGTERM, for example by a time box)
on 130 and 143 stdout says "INTERRUPTED, no result"; this does not mean that no tool exists"""
SHORT = """builtalready finds the existing open-source tool before you write your own.

  builtalready "markdown link checker"   search: say in a few words what you need
  builtalready setup                     once: build the local data files, for better results
  builtalready --help                    all commands and options"""
EXAM_USAGE = """builtalready exam <file> [options]
       builtalready --golden [--no-model]"""
EXAM_EPILOG = """The layout of an exam file and how to read the numbers:
https://github.com/AlparslanSemiz/builtalready/blob/main/docs/evaluation.md

exit codes: 0 measured (`--golden`: passed), 1 `--golden` failed, 2 usage error or something
could not be measured"""


class _Version(argparse.Action):
    """`--version`; the version is looked up only when it is asked for."""

    def __call__(self, parser: argparse.ArgumentParser, *_: object) -> None:
        """Print the version and exit."""
        print(f"builtalready {importlib.import_module('importlib.metadata').version(parser.prog)}")
        parser.exit()


def build_parser() -> argparse.ArgumentParser:
    """The parser of a search. It takes the options of a measurement too, but only the help of
    `builtalready exam` shows them (`exam_parser`)."""
    parser = Parser(
        prog="builtalready",
        usage=USAGE,
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    # the usage shows it; words need no quotes, but the shell may read some of them
    parser.add_argument("query", nargs="*", help=argparse.SUPPRESS)
    _search_options(parser)
    _conditions(parser)
    _output_options(parser)
    parser.add_argument("--exam", type=Path, help=argparse.SUPPRESS)
    _measurement_options(parser, shown=False)
    return parser


def exam_parser() -> argparse.ArgumentParser:
    """The help of `builtalready exam`. The command itself runs as `builtalready --exam <file>`."""
    parser = Parser(
        prog="builtalready exam",
        usage=EXAM_USAGE,
        description="Measure how often a search finds the right tool, on your own questions.",
        epilog=EXAM_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("file", help="exam file: top 10 and top 3, arms, history")
    _measurement_options(parser, shown=True)
    parser.add_argument("--no-model", action="store_true", help="only the arm without a model")
    parser.add_argument("--area", help="add the sources of this registry area, as in a search")
    return parser


def _search_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("search")
    group.add_argument(
        "--deep", action="store_true", help="web search with both model families, then the judge"
    )
    group.add_argument(
        "--no-model", action="store_true", help="turn the model path off (Codex, Claude)"
    )
    group.add_argument("--area", help="also scan the awesome lists of this registry area")
    group.add_argument(
        "--starred", action="store_true", help="also scan your own GitHub stars (needs gh login)"
    )
    group.add_argument(
        "--in-house",
        help="a tool you built yourself (registry `in_house`): check whether something better "
        "exists by now",
    )


def _conditions(parser: argparse.ArgumentParser) -> None:
    """The caller's own spec (every condition given here is "stated")."""
    group = parser.add_argument_group("conditions (--deep proves them)")
    group.add_argument("--job", help="the job to be done (also the query if none is given)")
    group.add_argument(
        "--must", action="append", help="a condition the tool must meet (repeatable)"
    )
    group.add_argument(
        "--must-not", action="append", help="something to exclude (never searched; repeatable)"
    )
    group.add_argument("--form", choices=spec_rules.FORMS, help="wanted form")
    group.add_argument(
        "--spec-json", help="spec as a JSON file or '-' (stdin); see schemas/spec.json"
    )


def _output_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("output")
    form = group.add_mutually_exclusive_group()
    form.add_argument(
        "--json", action="store_true", help="machine-readable output (docs/json-output.md)"
    )
    form.add_argument(
        "--table",
        action="store_true",
        help="the Markdown table with every column, also in a terminal (a pipe always gets it)",
    )
    group.add_argument(
        "--all",
        action="store_true",
        help="show every candidate (default: 10, in the Markdown table 15)",
    )
    group.add_argument("-h", "--help", action="help", help="show this help")
    group.add_argument("--version", action=_Version, nargs=0, help="show the version")


def _measurement_options(parser: argparse.ArgumentParser, shown: bool) -> None:
    for name, text in (
        ("--details", "also print the queries and the names that were found"),
        ("--cache", "take GitHub's answers from disk"),
        ("--fresh-model", "ask the model again instead of taking its stored answers"),
        ("--index-only", "measure the index of curated lists alone: no network, no model"),
        ("--golden", "measure the small question set of builtalready instead of a file"),
    ):
        parser.add_argument(name, action="store_true", help=text if shown else argparse.SUPPRESS)


def check(argv: Sequence[str]) -> None:
    """End the run here if the command line alone decides it: no argument at all, `--help`,
    `--version` or a wrong option. The search, which takes longer to load, parses it again."""
    if not argv:
        print(SHORT, file=sys.stderr)
        sys.exit(2)
    if argv[0] == "--exam" and {"-h", "--help"} & set(argv):  # `builtalready exam --help`
        exam_parser().print_help()
        sys.exit()
    build_parser().parse_args(argv)


def join_words(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Make the words of an unquoted need one query (None without any). Refused where a word may
    belong to an option before it (`--must works with Sentry`), looks like one or
    stands beside a quoted text."""
    words = args.query
    if len(words) > 1:
        options_with_text = (
            args.job, args.must, args.must_not, args.in_house, args.exam, args.golden
        )  # fmt: skip
        if any(options_with_text) or any(word.startswith("-") or " " in word for word in words):
            parser.error(f"put a text of several words in quotes: {sanitize(' '.join(words))[:60]}")
    args.query = " ".join(words) if words else None
