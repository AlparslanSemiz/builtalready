"""The spec: the prompt for the model's single call and the caller's own spec.

The spec is on together with the judge (`is_enabled`; `BUILTALREADY_JUDGE=1`, 0 turns it off) or
when the caller gives one (`--job`, `--must`, `--must-not`, `--form`, `--spec-json <file|->`; the
exam's oracle arm uses the same path). When off, the model gets the plain suggestion prompt. The
caller's spec is checked against the schema; a bad one is a command-line error (exit 2). The tool
never asks a question and waits.
"""

import argparse
import json
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, cast

from builtalready.core.candidate import Candidate
from builtalready.core.need import defaults, query_conditions, spec_rules
from builtalready.core.output_types import Spec as FinishedSpec
from builtalready.core.result import Result
from builtalready.infra import errors, json_schema
from builtalready.infra.net import NotApplicable, Unavailable, read_json
from builtalready.sources.local import catalog_names

VERSION = "4"  # bump when the prompt changes (part of the model cache key)
PROMPT = (
    "For the software need below (it may be in any language; write every field in English), "
    "return ONLY a JSON object (no prose, no code fence) with: "
    '"job": only the core job as a short phrase (what kind of tool it is, e.g. "uptime '
    'monitoring"), WITHOUT the conditions: every condition goes to must or must_not, never here; '
    '"form": {"value": one of cli, library, service (or server), action (CI action), app '
    '(end-user app), any (not stated), "origin"}; '
    '"language" and "platform": {"value": required programming language / runtime or platform, '
    'empty if none, "origin"} (platform is what the tool itself must run on, e.g. "Linux", not '
    'where the user happens to use it: "in CI", "on my laptop" and "at home" are not platform); '
    '"must": [up to 5 {"text": a required capability beyond the core job, short phrase, as the '
    'tool\'s own documentation would state it, "origin"}]; who uses it, how small the team or the '
    "server is, why or where it is used is context, not a capability: leave it out of must (never "
    '"suitable for small teams"); state each requirement once (an exclusion only in must_not, not '
    'also as "without X" in must); '
    '"must_not": [up to 5 {"text": something the user explicitly excludes, as a phrase that says '
    'what would break the wish, e.g. "requires Docker", "built with Electron", "cloud only", '
    '"origin"}]; "anchors": [tools the user wants an alternative to, '
    'GitHub "owner/repo" or name; empty if none]; "queries": [up to 3 short search queries, 2-4 '
    "words each, in the vocabulary a tool's own GitHub description/topics would use; never "
    'mention excluded things, no search qualifiers]; "names": [up to 8 existing open-source '
    'tools that satisfy the need and none of the exclusions, ONLY as GitHub "owner/repo", best '
    'first, not the anchors]. "origin" is "stated" if the need text states it explicitly, '
    '"assumed" if you inferred it. Do not ask questions; infer and mark as assumed. Do not '
    "use tools; answer from knowledge.\n\n"
)
KEY = "BUILTALREADY_JUDGE"  # 1 turns on (quick search too), 0 off; unset: on in a deep search
JSON_MAX = 64 * 1024  # bytes: limit of `--spec-json`


def is_enabled(deep: bool = False) -> bool:
    """Whether the spec and the judge are on: in every deep search, unless `KEY` says otherwise."""
    choice = os.environ.get(KEY)
    return choice == "1" if choice in ("0", "1") else deep


def build_prompt(query: str, given: spec_rules.Spec | None) -> str:
    """The model prompt: the need and, if any, the fields the caller fixed (as data)."""
    fixed = ""
    if given is not None:
        provided = {field: given[field] for field in given if spec_rules.is_given(given, field)}
        fixed = f"The caller fixed these fields (keep them): {json.dumps(provided)}\n\n"
    return f"{PROMPT}{fixed}Need: {query}"


def parse_input(data: object) -> spec_rules.Spec:
    """Turn the caller's partial spec (conditions as strings or objects) into the schema form.
    Raise `ValueError` with the field and a short reason if it breaks the schema, `TypeError` if
    it is not an object."""
    if not isinstance(data, dict):
        raise TypeError("the spec must be a JSON object")
    known = set(spec_rules.empty())
    if extra := set(data) - known:  # no names: input text never reaches the message
        raise ValueError(f"unknown fields: {len(extra)}")
    spec = spec_rules.split_absences(spec_rules.from_input(data), _limits()["must"])
    for field in spec_rules.LISTS:
        if any(condition["text"] == "" for condition in spec[field]):
            raise ValueError(f"{field}: a condition is empty")
    for field, limit in _limits().items():
        if len(spec[field]) > limit:  # the caller's conditions are never cut: too many is an error
            kind = "conditions" if field in spec_rules.LISTS else "items"
            raise ValueError(f"{field}: at most {limit} {kind} ({len(spec[field])} given)")
    if problems := json_schema.validator("spec")(spec):
        raise ValueError(f"the spec does not match the schema: {'; '.join(problems)[:200]}")
    return spec


def from_arguments(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> spec_rules.Spec | None:
    """The caller's spec from the command line, or None. Without a query the job becomes the
    query. `--spec-json` cannot be combined with the other options; a bad spec is a
    command-line error (exit 2)."""
    options = {"job": args.job, "must": args.must, "must_not": args.must_not, "form": args.form}
    options = {field: value for field, value in options.items() if value}
    if args.spec_json is not None and options:
        parser.error("--spec-json cannot be combined with the other spec options")
    try:
        given = _json(args.spec_json) if args.spec_json is not None else options or None
        given = None if given is None else parse_input(given)
    except (TypeError, ValueError) as error:
        parser.error(str(error))
    if given is not None and not (args.query or args.in_house):
        args.query = given["job"] or None
    return given


def with_defaults(given: spec_rules.Spec | None, values: dict[str, Any]) -> spec_rules.Spec:
    """The caller's spec with the defaults of the configuration files (`core.need.defaults`): a
    language or platform of the call wins, the call's conditions come first. Raise `ValueError`
    if both together break a limit of the schema."""
    spec = spec_rules.merge(spec_rules.from_input(defaults.spec_input(values)), given)
    for field, limit in _limits().items():
        if len(spec[field]) > limit:
            raise ValueError(
                f"{field}: the call and the configuration files give {len(spec[field])} "
                f"conditions, at most {limit}"
            )
    return spec


def _json(path: str) -> dict[str, Any]:
    """Read `--spec-json`: only a regular file or stdin, at most `JSON_MAX` bytes (size checked
    before and during the read, so FIFOs, devices and huge files are not read)."""
    try:
        if path == "-":
            payload = sys.stdin.buffer.read(JSON_MAX + 1)  # counts bytes, not characters
        else:
            file = Path(path)
            info = file.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > JSON_MAX:
                raise ValueError("--spec-json must be a regular file of at most 64 KB")
            with file.open("rb") as f:
                payload = f.read(JSON_MAX + 1)
        if len(payload) > JSON_MAX:
            raise ValueError("--spec-json must be at most 64 KB")
        return read_json(payload.decode("utf-8"))
    except (OSError, UnicodeDecodeError, Unavailable) as error:
        raise ValueError(f"cannot read --spec-json ({type(error).__name__})") from error


def query_for(query: str, spec: spec_rules.Spec) -> str:
    """The text to scan: the need without exclusions and their negation words (the need itself
    if nothing is left). The sources are English, so for a need in another language the job of
    the spec is scanned instead."""
    foreign = bool(spec["job"]) and query_conditions.is_non_english(query)
    text = spec["job"] if foreign else query
    return query_conditions.without_exclusions(text, spec_rules.excluded(spec)) or text


def channel_query(query: str, result: Result) -> str:
    """The text for the extra channels (local files): the model's first query, in the vocabulary
    of a tool's own description. Measured on 125 sentences, half of them Turkish: the right tool
    is among the first 5 of a channel 83 times, with the sentence itself 39 times. Without a
    model the query stays."""
    return next(iter(result.get("queries") or ()), query)


def write(result: Result, spec: spec_rules.Spec, given: spec_rules.Spec | None) -> spec_rules.Spec:
    """Write the spec to the result (`spec`, `assumptions`, `queries`) and return it. Excluded
    words are removed from the model queries (`query_conditions.clean_queries`). If the merged
    spec breaks the schema, the model's part is dropped and only the caller's stays (it passed
    the schema); no error is raised, a note says so."""
    spec["queries"] = query_conditions.clean_queries(spec["queries"], spec_rules.excluded(spec))
    # only the model's items drop, from the end
    spec, failed = spec_rules.fit_within(spec, _limits())
    notes = [f"{failed} of the model's conditions dropped by the limit"] if failed else []
    if json_schema.validator("spec")(spec):
        spec = spec_rules.merge(None, given)
        notes = ["the merged spec did not match the schema; the model's part was dropped"]
    job_stated = given is not None and spec_rules.is_given(given, "job")
    assumed = spec_rules.assumptions(spec, job_stated) + [
        {"field": "note", "text": note} for note in notes
    ]
    result["spec"] = cast("FinishedSpec", spec)  # it passed the schema
    result["assumptions"], result["queries"] = assumed, spec["queries"]
    return spec


def _limits() -> dict[str, int]:
    """Schema limits of the spec lists (`spec`)."""
    properties = json_schema.read("spec")["properties"]
    return {
        name: properties[name]["maxItems"]
        for name in (*spec_rules.LISTS, "anchors", "queries", "names")
    }


KNOWN_TOOL = 1000  # stars: "without zod" names a tool, "without downtime" does not


class SearchText(NamedTuple):
    """What may be searched for: `text` without the `refused` names, and the plain words that the
    need refuses but that stay in it (`kept`: "without downtime")."""

    text: str
    refused: set[str]
    kept: list[str]


def search_text(query: str) -> SearchText:
    """The need without the names it refuses. What is written as a name ("not Acme-internal") or is
    the name of a well-known repository in the local catalog leaves the machine in no search; a
    plain word says what is wanted and stays."""
    things = query_conditions.refused_things(query)
    written = query_conditions.written_as_names(query)
    refused = {
        thing for thing in things if " " in thing or thing in written or _is_known_tool(thing)
    }
    text = query_conditions.without_exclusions(query, refused) if refused else query
    if not text.strip():  # nothing but the refused name is left: do not search for that
        errors.stop("the need names only what you do not want: say what the tool should do")
    return SearchText(text, refused, [one for one in things if one not in refused])


def scan_without_refused(query: str, scan: Callable[[str], Result]) -> Result:
    """The scan of `search_text`. A refused repository is no candidate; the result names the words
    that stayed (`still_searched`)."""
    searched = search_text(query)
    result = scan(searched.text)
    result["query"] = query
    if searched.kept:
        result["still_searched"] = searched.kept
    result["candidates"] = [
        candidate
        for candidate in result["candidates"]
        if candidate["name"].rsplit("/", 1)[-1].lower() not in searched.refused
    ]
    return result


def _is_known_tool(word: str) -> bool:
    try:
        found = catalog_names.resolve_names([word], fresh=False)
    except NotApplicable:
        return False
    # a row of the local catalog has its stars there; the live ones ("?") are read much later
    counts = [(row.get("catalog") or {}).get("stars") for row in found]
    return any(isinstance(stars, int) and stars >= KNOWN_TOOL for stars in counts)


def without_model(
    query: str, scan: Callable[[str], Result], given: spec_rules.Spec | None
) -> Result:
    """Model path off: with a caller's spec, exclusions stay out of the search and the spec
    goes to the result. Without one, a known tool that the need refuses in plain words does."""
    if given is None:
        return scan_without_refused(query, scan)
    result = scan_without_refused(query_for(query, given), scan)
    result["query"] = query
    write(result, spec_rules.merge(None, given), given)
    return result


def resolve_names(names: list[str], groups: list[set[str]], loose: bool = False) -> list[Candidate]:
    """Resolve name guesses in the catalogs (`catalog_names.resolve_names`). With `loose` (spec
    on: names are "owner/name"), an "owner/name" without an exact match (moved repo, wrong owner)
    is also tried by repo name; on a clash the one that overlaps the need wins. `loose` reads the
    frozen catalog only: an "owner/name" it lacks is read live first (`named`), and the fresh
    catalog would answer with another name of a catalog repository."""
    fresh = not loose
    if loose:
        names = [
            name
            if "/" not in name or catalog_names.resolve_names([name], fresh=False)
            else name.rsplit("/", 1)[1]
            for name in names
        ]
    return catalog_names.resolve_names(names, groups, fresh=fresh)
