"""The `builtalready` command line: the parser and its checks."""

import argparse
import importlib.metadata
import sys
from typing import NoReturn

from builtalready.core.need import search_terms
from builtalready.core.safe_text import sanitize
from builtalready.eval import exam
from builtalready.llm import need_spec
from builtalready.sources import own_registry, remote_search

QUERY_MAX = 1000  # characters; a longer query is an error (registry matching grows quadratically)
EPILOG = """examples:
  builtalready "markdown link checker"
  builtalready --deep "self-hosted uptime monitor, must not need Docker" --json

One word is a name search; with two or more terms a model is asked too (Codex, then Claude).
A query that is not in English needs the model, because the local dictionary is English.

other commands (each but `exam` has its own --help):
  setup              build or update the local data files
  status             show the data files and the access to GitHub and the model CLIs
  init [DIR]         put the skill and the session hooks into a project for Claude Code
  news               new tools of the last days
  chose <name>       note which tool you took, as the result names it (`none`: built yourself)
  history            your searches and choices; they stay on this machine
  mcp                serve the search to agents over MCP (stdio)
  schema             print the JSON Schema of the --json output
  exam <file>        measure the hit rate on your own questions (docs/evaluation.md)

exit codes: 0 complete
            1 no source could be scanned (`--golden`: the golden run failed)
            2 usage error, or the result could not be measured
            3 incomplete result (the first line, or `incomplete_reasons` in the JSON, says why)
            130 interrupted (Ctrl-C)
            143 terminated (SIGTERM, for example by a time box)
on 130 and 143 stdout says "INTERRUPTED, no result"; this does not mean that no tool exists"""


class Parser(argparse.ArgumentParser):
    """An argparse parser whose own errors (unknown option, extra argument) are sanitized
    before they reach the terminal (`sanitize`: no raw ESC or format characters)."""

    def error(self, message: str) -> NoReturn:
        """Print the usage line and the sanitized message, then exit with code 2."""
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {sanitize(message)}\n")


def _version() -> str:
    return importlib.metadata.version("builtalready")


def build_parser() -> argparse.ArgumentParser:
    """The parser of `builtalready`, with the exam and spec flags."""
    parser = Parser(
        prog="builtalready",
        description="Find the existing open-source tool before you write your own.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("query", nargs="*", help="the need; quotes keep it safe from the shell")
    parser.add_argument("--version", action="version", version=f"builtalready {_version()}")
    parser.add_argument("--area", help="also scan the awesome lists of this registry area")
    parser.add_argument(
        "--in-house",
        help="a tool you built yourself (registry `in_house`): check whether something better "
        "exists by now",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--json", action="store_true", help="machine-readable output (docs/json-output.md)"
    )
    output.add_argument(
        "--table",
        action="store_true",
        help="the Markdown table with every column, also in a terminal (a pipe always gets it)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="show every candidate (default: 10, in the Markdown table 15)",
    )
    parser.add_argument(
        "--golden", action="store_true", help="measure the hit rate on the golden queries (network)"
    )
    parser.add_argument(
        "--starred", action="store_true", help="also scan your own GitHub stars (needs gh login)"
    )
    parser.add_argument(
        "--no-model", action="store_true", help="turn the model path off (Codex, Claude)"
    )
    parser.add_argument(
        "--deep", action="store_true", help="web search with both model families, then the judge"
    )
    exam.flags(parser)
    need_spec.flags(parser)
    return parser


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


def verify(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Check the command line: exactly one of a query and `--in-house`; the query has at most
    `QUERY_MAX` characters and contains a search term; `--area` is an area of the registry."""
    query = (args.query or "").strip()
    if bool(args.in_house) == bool(query):
        parser.error("give a query or --in-house (exactly one)")
    if query.startswith("--"):  # argparse takes a single argument with spaces for the query
        parser.error(f"a query cannot start with '--' (is it an option?): {sanitize(query)[:60]}")
    if len(query) > QUERY_MAX:
        parser.error(f"a query can have at most {QUERY_MAX} characters ({len(query)})")
    terms, language = search_terms.parse_terms(query, remote_search.dictionary())
    if query and not terms and language is None:
        parser.error("the query has no search term (only punctuation or filler words)")
    _verify_area(parser, args.area)


# What a measurement takes; any other option would be ignored, and the numbers would then belong
# to something else than what was asked for.
EXAM_TAKES = {"exam", "details", "cache", "no_model", "fresh_model", "area", "index_only"}
GOLDEN_TAKES = {"golden", "no_model"}


def verify_measurement(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Check the command line of `--exam` and `--golden`: only options that they take, and
    `--area` is an area of the registry."""
    mode, takes = ("--exam", EXAM_TAKES) if args.exam else ("--golden", GOLDEN_TAKES)
    for name, value in vars(args).items():
        if name not in takes and value != parser.get_default(name):
            given = "a need" if name == "query" else f"--{name.replace('_', '-')}"
            parser.error(f"{mode} does not take {given}")
    _verify_area(parser, args.area)


def _verify_area(parser: argparse.ArgumentParser, area: str | None) -> None:
    areas = _known_areas()
    if area is not None and area not in areas:
        parser.error(f"unknown area: {sanitize(area)} (known: {', '.join(sorted(areas))})")


def _known_areas() -> set[str]:
    """The areas of the registry that `--area` accepts."""
    sources = own_registry.load()["sources"]
    return {area for source in sources for area in own_registry.areas(source)} - {"general"}
