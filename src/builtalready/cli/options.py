"""The `builtalready` command line: the parser and its checks, and the start of a command run
(`enable_speedups`: persistent cache, GraphQL batch reads, GitHub allowance guard)."""

import argparse
import sys
from typing import NoReturn

from builtalready.core import ranking
from builtalready.core.parsing import sanitize
from builtalready.eval import exam
from builtalready.infra import paths
from builtalready.llm import need_spec
from builtalready.sources import github_allowance, github_batch, registry, remote_search

QUERY_MAX = 1000  # characters; a longer query is an error (registry matching grows quadratically)
EPILOG = """examples:
  builtalready "markdown link checker"
  builtalready --deep "self-hosted uptime monitor, must not need Docker" --json

One word is a name search; with two or more terms a model is asked too (Codex, then Claude).
A query that is not in English needs the model, because the local dictionary is English.

other commands (each has its own --help):
  setup              build or update the local data files
  status             show the data files and the access to GitHub and the model CLIs
  news               new tools of the last days
  exam <file>        measure the hit rate on your own questions

exit codes: 0 complete
            1 no source could be scanned (`--golden`: the golden run failed)
            2 usage error, or the result could not be measured
            3 incomplete result (the reasons are printed above the table)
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


def build_parser() -> argparse.ArgumentParser:
    """The parser of `builtalready`, with the exam and spec flags."""
    parser = Parser(
        prog="builtalready",
        description="Find the existing open-source tool before you write your own.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("query", nargs="?")
    parser.add_argument("--area", help="also scan the awesome lists of this registry area")
    parser.add_argument(
        "--in-house",
        help="a tool you built yourself (registry `in_house`): check whether something better "
        "exists by now",
    )
    parser.add_argument(
        "--json", action="store_true", help="machine-readable output (docs/json-output.md)"
    )
    parser.add_argument(
        "--all", action="store_true", help="show every candidate in the table (default: 15)"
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
    terms, language = ranking.parse_terms(query, remote_search.dictionary())
    if query and not terms and language is None:
        parser.error("the query has no search term (only punctuation or filler words)")
    areas = {area for source in registry.load()["sources"] for area in registry.areas(source)} - {
        "general"
    }
    if args.area is not None and args.area not in areas:
        parser.error(f"unknown area: {sanitize(args.area)} (known: {', '.join(sorted(areas))})")


def enable_speedups() -> None:
    """At the start of a command run: turn on the persistent cache of repository size and
    README, with GraphQL batch reads (`github_batch`), and read the core GitHub allowance. If it
    is low, throttled mode and a single line (`github_allowance`)."""
    github_batch.enable(paths.cache_dir() / "github-repos")
    github_allowance.read()
    if github_allowance.is_throttled():
        print(github_allowance.throttled_line(), file=sys.stderr)
