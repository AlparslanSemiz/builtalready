"""`builtalready "<need>"`: the search command, from the arguments to the list, table or JSON."""

import argparse
import json
import os
import shutil
import signal
import sys
import time

from builtalready.cli import checks, history, options
from builtalready.core.judgment import license_notes
from builtalready.core.need import defaults
from builtalready.core.need.spec_rules import CHOICES, Spec, is_given
from builtalready.core.output_types import Defaults, Scope
from builtalready.core.result import Result, reasons_of
from builtalready.core.safe_text import sanitize
from builtalready.core.view import brief, json_view, render, terminal
from builtalready.core.wording import INTERRUPTED
from builtalready.eval import exam
from builtalready.infra import config, errors, github_quota, paths, progress
from builtalready.infra.process import HANGUP, close_children_on, ignore_stops, kill_children
from builtalready.llm import expansion, need_spec, routing, web_search
from builtalready.search import channels, pipeline
from builtalready.search.one_query import SearchOptions
from builtalready.sources import own_registry
from builtalready.sources.github import github_allowance, github_batch
from builtalready.sources.local import catalog, needs
from builtalready.sources.registries import container_images, ecosystems

INTERRUPT_EXIT = 130  # Ctrl-C (128 + SIGINT)
TERMINATED_EXIT = 143  # 128 + SIGTERM
WIDEST = 120  # columns of the list; longer lines are hard to read
_STOPPED: dict[str, int] = {}  # the exit code of the first stop signal
INCOMPLETE_EXIT = 3  # a search or a requested model path failed, or there is no candidate


def _attributions(result: Result) -> list[str]:
    """The credit lines of the data sources that took part."""
    from_catalog = any("catalog" in source for source in result["sources_checked"])
    attributions = ["Catalog data: " + catalog.ATTRIBUTION] if from_catalog else []
    if any(candidate.get("recipes") for candidate in result["candidates"]):
        attributions.append("Need texts: " + needs.ATTRIBUTION)
    return attributions + channels.fresh_note()


def table(result: Result, everything: bool = False) -> str:
    """The Markdown table (`render.table`) and the attributions of the data sources."""
    return render.table(result, _attributions(result), everything, brief.lines(result))


def _screen() -> terminal.Screen:
    """Width and colour of the terminal (https://no-color.org; on Windows only Windows Terminal
    is known to read colour codes)."""
    width = min(shutil.get_terminal_size().columns, WIDEST)
    plain = os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb"
    known = sys.platform != "win32" or "WT_SESSION" in os.environ
    return terminal.Screen(width, colour=known and not plain)


def in_house_queries(name: str) -> list[str]:
    """The stored queries of an in-house tool (`[[in_house]]` in the registry)."""
    for entry in own_registry.load()["in_house"]:
        if entry["name"] == name:
            return entry["queries"]
    return errors.stop(f"the registry has no such in-house tool: {sanitize(name)}")


def main(argv: list[str] | None = None) -> None:
    """Entry point of the command line. On Ctrl-C or SIGTERM (for example from a time box): the
    child process groups (gh, Codex) are closed, no traceback is printed, stdout says
    INTERRUPTED (so that empty output is not taken for "no candidate"), the exit code is 130 or
    143, and running network reads are not waited for. A closed terminal (SIGHUP) closes the
    children too; nobody reads a message then, so the signal itself ends the command."""
    _STOPPED.clear()
    with close_children_on(*HANGUP):  # puts the handler of SIGTERM back too
        signal.signal(signal.SIGTERM, lambda *_: _abort(TERMINATED_EXIT))
        try:
            _run(argv)
        except KeyboardInterrupt:
            _abort(INTERRUPT_EXIT)


def _abort(code: int) -> None:
    """Close the children and exit. A second signal before `ignore_stops` runs this again from
    the start, inside the first run or instead of it: the exit code stays that of the first."""
    code = _STOPPED.setdefault("code", code)
    ignore_stops()
    progress.stop()
    kill_children()
    print(INTERRUPTED, flush=True)
    print("builtalready: interrupted", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # do not wait for the running reads of the thread pools


def _run(argv: list[str] | None) -> None:
    parser = options.build_parser()
    args = parser.parse_args(argv)
    options.join_words(parser, args)
    if args.exam or args.golden:  # measurements do not depend on configuration files
        with config.ignored():
            checks.verify_measurement(parser, args)
            _measure(args)
        return
    with github_quota.limited_waits():  # a search answers in time; measurements stay patient
        _search(parser, args)


def _search(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    # The spec from the caller (without a query, its job becomes the query).
    given = need_spec.from_arguments(parser, args)
    checks.verify(parser, args)
    given, defaults_view = _with_defaults(parser, args, given)
    # after the merge: a word can come from the call, `--spec-json` or a condition of your file
    said = [args.query, args.in_house, args.job, *(args.must or []), *(args.must_not or [])]
    said += in_house_queries(args.in_house) if args.in_house else []
    merged = json.dumps(given or {}, ensure_ascii=False)
    config.refuse_private([str(text) for text in said if text] + [merged])
    # stage lines for a person; `2>&1` in a script stays clean
    with progress.shown(sys.stderr.isatty()):
        progress.progress(f"started: {sanitize(args.query or args.in_house)[:60]}")
        if args.deep and not args.no_model:
            _warn_without_judge()
        enable_speedups()
        search_options = SearchOptions(args.area, args.starred)
        model = _model_input(args, given)
        queries = in_house_queries(args.in_house) if args.in_house else [args.query]
        start = time.monotonic()
        results = [pipeline.scan(query, search_options, model=model) for query in queries]
    if defaults_view is not None:
        _attach_defaults(results, defaults_view)
    for result in results:
        license_notes.add(result)  # the rules of the files are known only here
    if not args.in_house:
        history.add_search(results[0], args.deep, time.monotonic() - start)
    _print(results, args)


def _warn_without_judge() -> None:
    """Say at the start of a deep search that no model can judge now."""
    family, reason = routing.who("judge")
    if not family:
        print(f"builtalready: no verdict possible now, {reason}", file=sys.stderr)


def _model_input(args: argparse.Namespace, given: Spec | None) -> expansion.Model:
    """The `model` argument of `pipeline.scan` that the command line asks for."""
    if given or args.deep:  # `--deep` turns the web search on
        return expansion.ModelPlan(
            given=given, off=args.no_model, web=web_search.deep(args.deep), deep=args.deep
        )
    return not args.no_model


def _attach_defaults(results: list[Result], view: Defaults) -> None:
    """Add the `defaults` view to each result; its conditions were checked only if the judge
    gave a verdict."""
    for result in results:
        judged = (result.get("judge") or {}).get("verdict") is not None
        result["defaults"] = {**view, "judged": judged}


def _measure(args: argparse.Namespace) -> None:
    """`--exam` and `--golden`."""
    if args.exam:
        exam.execute(
            args.exam,
            lambda item, model: pipeline.scan(item, SearchOptions(args.area), model=model),
            exam.settings(args),
        )
    else:
        exam.golden(lambda item, model: pipeline.scan(item, model=model), model=not args.no_model)


def _with_defaults(
    parser: argparse.ArgumentParser, args: argparse.Namespace, given: Spec | None
) -> tuple[Spec | None, Defaults | None]:
    """The defaults of the configuration files: they join the spec when there is one (the
    caller gave one, or the judge runs); the `defaults` view of the result says what took part."""
    if (loaded := config.load()) is None:
        return given, None
    overridden = {"registry"} if os.environ.get(own_registry.VARIABLE) else set()
    if given is not None:
        overridden |= {field for field in CHOICES if is_given(given, field)}
    if given is not None or need_spec.is_enabled(args.deep):
        try:
            given = need_spec.with_defaults(given, loaded.values)
        except ValueError as error:
            parser.error(str(error))
    files: list[tuple[Scope, str]] = [(scope, str(path)) for scope, path in loaded.files]
    keys: dict[str, Scope] = {
        key: scope for key, scope in loaded.origin.items() if key not in overridden
    }
    return given, defaults.view(files, keys, loaded.values, judged=False)


def _print(results: list[Result], args: argparse.Namespace) -> None:
    """Print the results as JSON, as a list for a person at a terminal, or as the table, and end
    with the exit code of an incomplete one."""
    if args.json:
        output = [json_view.build(item, args.all) for item in results]
        print(json.dumps(output if args.in_house else output[0], ensure_ascii=False, indent=1))
    elif sys.stdout.isatty() and not args.table:
        screen = _screen()
        views = (terminal.view(item, _attributions(item), screen, args.all) for item in results)
        print("\n\n".join(views))
    else:
        print("\n\n".join(table(item, args.all) for item in results))
    if not all(item["sources_checked"] for item in results):
        sys.exit("builtalready: no source could be scanned; ignore this result")
    if any(reasons_of(item) for item in results):  # "could not look", not "none"
        where = "`incomplete_reasons`" if args.json else "the first line of the result"
        print(f"builtalready: INCOMPLETE RESULT (exit 3); {where} says why", file=sys.stderr)
        sys.exit(INCOMPLETE_EXIT)


def enable_speedups() -> None:
    """At the start of a command run: turn on the persistent caches (repository measures and READMEs
    with their batched reads, ecosyste.ms, container images) and read the core GitHub allowance. If
    it is low, throttled mode and a single line (`github_allowance`)."""
    github_batch.enable(paths.cache_dir() / "github-repos")
    ecosystems.enable(paths.cache_dir() / "ecosystems")
    container_images.enable(paths.cache_dir() / "images")
    github_allowance.read()
    if github_allowance.is_throttled():
        print(github_allowance.throttled_line(), file=sys.stderr)
