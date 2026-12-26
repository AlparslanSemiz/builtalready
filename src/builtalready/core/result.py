"""The result of a search (pure): the dictionary that the pipeline builds step by step, and what
can be said about it: which sources are missing, whether it is complete, and how the results of
several queries are put together. `json_view` makes the printed JSON from it.

A field that is not `NotRequired` is there from the first scan; any other one only after the step
named at it has set it."""

from collections.abc import Sequence
from typing import Any, NotRequired, TypedDict

from builtalready.core.candidate import Candidate
from builtalready.core.output_types import Defaults

REQUIRED = ("github-search", "model-query")  # if unavailable, the result is incomplete


class Findings(TypedDict):
    """What a scan found and could not reach. The exam also builds one for a measurement that did
    not run a search."""

    candidates: list[Candidate]  # the tools found, in the order they are shown
    sources_checked: list[str]  # sources that answered
    unavailable: dict[str, str]  # what failed -> why
    not_applicable: dict[str, str]  # source -> why it does not apply here or rejected the query
    model: str  # one line on what the model did, or why it did not; empty for a plain scan
    # repositories that GitHub does not have (404), `owner/name` in lower case
    not_found: NotRequired[list[str]]
    neighbors: NotRequired[list[str]]  # GitHub topics that were searched too

    # --- the model (`llm.expansion`, `llm.routing`) ---

    queries: NotRequired[list[str]]  # the queries the model suggested
    models: NotRequired[dict[str, Any]]  # step -> model family; "failed": step -> reason
    model_names: NotRequired[list[str]]  # tool names the model gave that may have no candidate
    name_guesses: NotRequired[dict[str, list[str]]]  # "given", "found", "checked" (for the judge)
    spec: NotRequired[dict[str, Any]]  # the spec of the need (`need_spec.write`)
    assumptions: NotRequired[list[dict[str, str]]]  # what the model assumed in the spec

    # --- later steps ---

    web: NotRequired[dict[str, Any]]  # web search: family, note, incomplete, candidates
    unverified: NotRequired[list[dict[str, str]]]  # extra-channel names that could not be checked
    hub_neighbors: NotRequired[list[str]]  # names added from the hub index for the judge
    channel_pool: NotRequired[list[str]]  # extra-channel names added to the judge's pool
    channel_others: NotRequired[list[str]]  # the same from the model's other queries
    judge: NotRequired[dict[str, Any]]  # verdict, reason, counts, details (`output_types.Judge`)

    # --- the end (`pipeline`, `cli.find`) ---

    searches: NotRequired[dict[str, Any]]  # GitHub searches used and skipped
    unresolved_names: NotRequired[list[str]]  # model names that no candidate stands for
    extra_incomplete: NotRequired[list[str]]  # reasons for incompleteness that steps added
    conditions_checked: NotRequired[bool]  # False: the need states conditions nobody checked
    incomplete: NotRequired[bool]
    incomplete_reasons: NotRequired[list[str]]
    defaults: NotRequired[Defaults]  # standing conditions of a configuration file


class Result(Findings):
    """One search result: the findings for a need."""

    query: str  # the need as given
    registry_matches: list[dict[str, str]]  # your own registry's entries that match the need


def spec_of(result: Findings) -> dict[str, Any]:
    """Return the spec of the need, for a step that runs after `need_spec.write` (`KeyError`
    before it)."""
    if "spec" not in result:
        raise KeyError("spec")
    return result["spec"]


def source_note(name: str) -> bool:
    """Tell whether an `unavailable` key names a whole source, which can make a result incomplete.

    The table and the exam share this rule: a source name has no "/" before any detail in
    parentheses. Notes about one candidate or side data do (`repos/…`, `ecosyste.ms/…`,
    `deps.dev/…`). Free text in parentheses, such as a model query, does not count."""
    return "/" not in name.split(" (", 1)[0]


def missing_sources(result: Findings) -> list[str]:
    """Return the sources that could not be searched (see `source_note`); any makes a query
    unmeasured."""
    return [name for name in result["unavailable"] if source_note(name)]


def incomplete_reasons(result: Result) -> list[str]:
    """Return why the result is incomplete (empty means complete). Reasons: GitHub search or one
    of its variants was unavailable or partial; a requested model sub-query was unavailable; the
    model was wanted but unavailable (turning it off is not incomplete); the judge gave no
    verdict or did not see every candidate of its pool ("judge 36/46"); with no candidates, a
    source was unavailable (`source_note`, the exam's rule; candidates from extra channels,
    `extra_channel`, do not count). Reasons the search added (`extra_incomplete`: GitHub
    allowance used up, Turkish query without the model) come first. Finding candidates does not
    make a result complete. The caller can tell "none" from "not checked": this goes to the table
    header, the JSON and the exit code."""
    unavailable = result["unavailable"]
    required_missing = [name for name in unavailable if name.split(" (")[0] in REQUIRED]
    reasons = [
        *result.get("extra_incomplete", []),
        *(f"{name} unavailable" for name in required_missing),
    ]
    model = result.get("model") or ""
    if model.startswith("model unavailable") and not model.startswith("model unavailable: off"):
        reasons.append(model)
    if (web := result.get("web")) and web.get("incomplete"):
        reasons.append(f"web search incomplete: {web['note']}")
    if judge := result.get("judge"):  # asked for: no verdict, or candidates nobody looked at
        gaps = [gap for gap in judge.get("incomplete", ()) if gap.startswith("judge ")]
        reasons += gaps if judge["verdict"] else [str(judge["reason"])] * (not reasons)
    if not [candidate for candidate in result["candidates"] if not candidate.get("extra_channel")]:
        reasons += [
            f"{name} unavailable"
            for name in unavailable
            if source_note(name) and name not in [*required_missing, "web"]  # web is handled above
        ]
    return reasons


def not_found(result: Findings) -> list[str]:
    """Return repositories verified missing on GitHub by HTTP 404 (`owner/name`, lower case, from
    `sources/enrich.py`); they are dropped from the candidates."""
    return result.get("not_found", [])


def merge_notes(result: Findings, extras: Sequence[Findings]) -> None:
    """Merge sub-query notes (the first one wins) and verified-missing sets into `result` (the
    product and the exam baseline share this)."""
    for extra in extras:
        for name, reason in extra["unavailable"].items():
            result["unavailable"].setdefault(name, reason)
    absent = {
        *not_found(result),
        *(repo for sub_result in extras for repo in not_found(sub_result)),
    }
    result["not_found"] = sorted(absent)


def drop_not_found(result: Findings) -> None:
    """Drop verified-missing repositories from `result["candidates"]` (merged sub-queries
    included)."""
    absent = set(not_found(result))
    result["candidates"] = [
        candidate
        for candidate in result["candidates"]
        if str(candidate["name"]).lower() not in absent
    ]
