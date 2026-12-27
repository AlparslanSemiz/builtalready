"""The checks of a search command line that need the registry and the dictionary. The parser itself
(`options`) stays without them, so `--help` and a wrong option answer at once."""

import argparse

from builtalready.core.need import search_terms
from builtalready.core.safe_text import sanitize
from builtalready.sources import own_registry, remote_search

QUERY_MAX = 1000  # characters; a longer query is an error (registry matching grows quadratically)


def verify(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Check the command line: exactly one of a query and `--in-house`; the query has at most
    `QUERY_MAX` characters and contains a search term; `--area` is an area of the registry."""
    query = (args.query or "").strip()
    if args.in_house and query:
        parser.error("give a query or --in-house, not both")
    if not args.in_house and not query:
        parser.error('say what you need, for example: builtalready "csv diff viewer"')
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
