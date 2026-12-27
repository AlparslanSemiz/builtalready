"""`builtalready check owner/name`: the facts about one tool that somebody already has in mind, and
with `--must` or `--must-not` the proof of each condition. It looks for no other tool."""

import argparse
import json
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import cast

from builtalready.cli import find
from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import candidate_from_repo, empty_candidate, is_repo
from builtalready.core.install import ownership
from builtalready.core.output_types import Spec
from builtalready.core.result import ModelState, Result, reasons_of
from builtalready.core.view import brief, json_view, tool_view
from builtalready.infra import command_line, config, errors
from builtalready.infra.disk_cache import run_scope
from builtalready.infra.net_errors import NotApplicable
from builtalready.llm import judge, named, need_spec
from builtalready.search import last_order, own_registry_match, scoring
from builtalready.sources import enrich, license_files, own_registry, remote_search
from builtalready.sources.local import catalog_names, hub_index
from builtalready.sources.registries import fitting_packages, package_use, windows_packages

JOB = brief.OWN_JOB


def main(argv: Sequence[str]) -> None:
    """Check one repository and print what is known, proven and open."""
    args = _arguments(argv)
    find.enable_speedups()
    with run_scope():  # what one step reads the next ones take from memory
        result = _look(args.name)
        if args.package:
            result["candidates"][0]["asked_package"] = args.package
        _add_facts(result)  # first: the judge asks whether it is a library
        if args.must or args.must_not:
            _prove(result, args)
    result["incomplete_reasons"] = reasons_of(result)
    result["incomplete"] = bool(result["incomplete_reasons"])
    if args.json:
        print(json.dumps(json_view.build(result), ensure_ascii=False, indent=1))
    else:
        print(tool_view.view(result, datetime.now(UTC).date()))
    if result["incomplete"]:
        print("builtalready: INCOMPLETE RESULT (exit 3)", file=sys.stderr)
        sys.exit(find.INCOMPLETE_EXIT)


def _arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = command_line.Parser(
        prog="builtalready check",
        description="Check one tool that you already have in mind: is it alive, who uses it, which "
        "package is its own, and with conditions what its own text proves (a model reads it: your "
        "conditions and the README go to Codex or Claude). It compares nothing.",
    )
    parser.add_argument(
        "name", help="the repository on GitHub, owner/name; a well-known name alone works too"
    )
    parser.add_argument("--must", action="append", metavar="TEXT", help="a condition (repeatable)")
    parser.add_argument(
        "--must-not", action="append", metavar="TEXT", help="what rules it out (repeatable)"
    )
    parser.add_argument(
        "--no-model", action="store_true", help="ask no model: conditions stay unchecked"
    )
    parser.add_argument("--json", action="store_true", help="the result as JSON")
    args = parser.parse_args(argv)
    config.refuse_private([args.name, *(args.must or []), *(args.must_not or [])])
    given = _name_in(args.name)
    args.package = ""
    if not is_repo(given):
        args.name, args.package = _repository_of(given, parser)
    else:
        args.name = given
    return args


# https://github.com/o/a/issues, git@github.com:o/a.git
ON_GITHUB = re.compile(r"^(?:git\+)?(?:https?://|git@)?(?:www\.)?github\.com[/:]")
# https://www.npmjs.com/package/a, npm:a
ON_REGISTRY = re.compile(
    r"^(?:(?:https?://)?(?:www\.)?(?:npmjs\.com/package|pypi\.org/project)/|npm:|pypi:)"
)


def _name_in(text: str) -> str:
    """The repository or the package in what somebody has at hand: a name or an address."""
    text = re.split(r"[?#]", text.strip())[0].strip("/")
    is_package = ON_REGISTRY.match(text) is not None
    is_address = is_package or ON_GITHUB.match(text) is not None
    text = ON_REGISTRY.sub("", ON_GITHUB.sub("", text)).removesuffix(".git")
    if not is_address:
        return text
    parts = 1 if is_package and not text.startswith("@") else 2
    return "/".join(text.split("/")[:parts])


def _repository_of(name: str, parser: argparse.ArgumentParser) -> tuple[str, str]:
    """The repository of a bare name: the one well-known repository called so, else the one that
    the npm or PyPI package of this name gives as its source, then with the name of the package.
    Says which one was read."""
    known = [] if name.startswith("@") else _repos_called(name)
    is_bare = "/" not in name or name.startswith("@")
    if not is_bare:  # "acme:tools/bat" is no other project with the same last word
        found: dict[str, str] = {}
    elif len(known) == 1:
        found = {known[0]: "a well-known repository"}
    else:
        found = {} if known else named.repositories_of(name)
    if len(found) == 1:
        repo, reason = next(iter(found.items()))
        print(f"builtalready check: {name} is read as {repo} ({reason})", file=sys.stderr)
        return repo, name if repo not in known else ""
    said = [*known, *(f"{repo} ({reason})" for repo, reason in found.items())]
    hint = f"; did you mean {' or '.join(said)}?" if said else ""
    return parser.error(
        f"give the repository as owner/name, for example: sharkdp/bat{hint}; to look a name up: "
        f"builtalready {name}"
    )


def _repos_called(name: str) -> list[str]:
    """The well-known repositories of that name in the local catalog."""
    try:
        found = catalog_names.resolve_names([name.rsplit("/", 1)[-1]], fresh=False)
    except errors.ERRORS:
        return []
    return [str(row["name"]) for row in found[:3]]


def _known(name: str) -> str:
    names = _repos_called(name)
    said = f"; did you mean {' or '.join(names)}?" if names else ""
    return f"{said}; to look a name up: builtalready {name}"


def _look(name: str) -> Result:
    """The result with this one repository as GitHub has it today; ends if GitHub has none."""
    result: Result = {
        "query": name,
        "registry_matches": [],
        "candidates": [_row(name)],
        "sources_checked": ["github"],
        "unavailable": {},
        "not_applicable": {},
        "not_found": [],
        "neighbors": [],
        "model": "",
        "only_one": True,
    }
    enrich.refresh(result, [result["candidates"][0]["name"]])
    if not result["candidates"]:
        errors.stop(f"GitHub has no public repository {name}{_known(name)}", "failed")
    return result


def _row(name: str) -> Candidate:
    """The row as a search has it: with the language, which leads to the packages."""
    try:
        return candidate_from_repo(json.loads(remote_search.read_github(f"repos/{name}")))
    except errors.ERRORS:  # `enrich.refresh` finds out whether it exists
        return empty_candidate(name, f"https://github.com/{name}")


def _prove(result: Result, args: argparse.Namespace) -> None:
    """The judge of a deep search, for this one tool. The job is `JOB`, never the description
    itself: that is a stranger's text and stays inside the fence of the prompt."""
    try:
        given = {"job": JOB, "must": args.must or [], "must_not": args.must_not or []}
        result["spec"] = cast("Spec", need_spec.parse_input(given))
    except ValueError as error:
        errors.stop(str(error), "usage")
    try:
        if args.no_model:
            raise NotApplicable("turned off (--no-model)")
        result["model_state"] = ModelState("answered", "")  # no search terms were wanted of it
        judge.evaluate(result, deep=True)
    except errors.ERRORS as error:
        result["judge"] = {"verdict": None, "reason": f"judge: {errors.reason_of(error)}"}
    judged = result.get("judge") or {}
    if not judged.get("verdict"):
        result["extra_incomplete"] = ["the conditions were not checked"]


def _add_facts(result: Result) -> None:
    """Lists, use, packages, Scorecard, license and warnings, as for a row of a search."""
    hub_index.count_awesome_lists(result["candidates"])
    last_order.count_use(result)
    scoring.add_scorecard_and_packages(result)
    fitting_packages.add_adapters(result["candidates"][0])
    ownership.prefer_asked(result["candidates"][0])
    package_use.count_installed(result["candidates"])
    package_use.note(result["candidates"])
    windows_packages.add(result["candidates"])
    package_use.count_dependencies(result["candidates"][0])
    license_files.add(result)
    own_registry_match.mark(own_registry.load(), result)
