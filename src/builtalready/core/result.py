"""The result of a search (pure): the dictionary that the pipeline builds step by step, and what
can be said about it: which sources are missing, whether it is complete, and how the results of
several queries are put together. `json_view` makes the printed JSON from it.

A field that is not `NotRequired` is there from the first scan; any other one only after the step
named at it has set it."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NamedTuple, NotRequired, TypedDict

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failure, Failures, Side, labels, source_of
from builtalready.core.output_types import (
    Assumption,
    Defaults,
    Judge,
    Models,
    RegistryMatch,
    Searches,
    Spec,
    Unverified,
    Web,
)

# The rows that a reader sees first: the list for a terminal and the short JSON end there, so only
# these get package names and, if they came up late, a live read (`search.last_order`).
FIRST_ROWS = 10
TABLE_ROWS = 15  # rows of the Markdown table; renames and your registry are looked up for these
REQUIRED = ("github-search", "model-query")  # if unavailable, the result is incomplete


class ModelState(NamedTuple):
    """What became of the question to the model; `Findings.model` is only its text."""

    outcome: Literal["answered", "failed", "off"]  # turned off is a choice, no failure
    reason: str = ""  # why it did not answer


class Findings(TypedDict):
    """What a scan found and could not reach. The exam also builds one for a measurement that did
    not run a search."""

    candidates: list[Candidate]  # the tools found, in the order they are shown
    sources_checked: list[str]  # sources that answered
    unavailable: Failures  # what failed -> why (the kind of the key: `failures`)
    not_applicable: dict[str, str]  # source -> why it does not apply here or rejected the query
    model: str  # one line on what the model did, or why it did not; empty for a plain scan
    model_state: NotRequired[ModelState]  # missing: no model was asked
    # repositories that GitHub does not have (404), `owner/name` in lower case
    not_found: NotRequired[list[str]]
    neighbors: NotRequired[list[str]]  # GitHub topics that were searched too

    # --- the model (`llm.expansion`, `llm.routing`) ---

    queries: NotRequired[list[str]]  # the queries the model suggested
    models: NotRequired[Models]  # step -> model family; "failed": step -> reason
    model_names: NotRequired[list[str]]  # tool names the model gave that may have no candidate
    name_guesses: NotRequired[dict[str, list[str]]]  # "given", "found", "checked" (for the judge)
    spec: NotRequired[Spec]  # the spec of the need (`need_spec.write`)
    assumptions: NotRequired[list[Assumption]]  # what the model assumed in the spec

    still_searched: NotRequired[list[str]]  # excluded words that stayed in the search text

    # --- later steps ---

    web: NotRequired[Web]
    unverified: NotRequired[list[Unverified]]  # extra-channel names that could not be checked
    hub_neighbors: NotRequired[list[str]]  # names added from the hub index for the judge
    channel_pool: NotRequired[list[str]]  # extra-channel names added to the judge's pool
    channel_others: NotRequired[list[str]]  # the same from the model's other queries
    judge: NotRequired[Judge]

    # --- the end (`pipeline`, `cli.find`) ---

    searches: NotRequired[Searches]  # GitHub searches used and skipped
    unresolved_names: NotRequired[list[str]]  # model names that no candidate stands for
    extra_incomplete: NotRequired[list[str]]  # reasons for incompleteness that steps added
    only_one: NotRequired[bool]  # `builtalready check`: one tool, nothing to compare
    read_as: NotRequired[str]  # `check` with a package or a bare name: which repository was read
    conditions_checked: NotRequired[bool]  # False: the need states conditions nobody checked
    incomplete: NotRequired[bool]
    incomplete_reasons: NotRequired[list[str]]
    defaults: NotRequired[Defaults]  # standing conditions of a configuration file


class Result(Findings):
    """One search result: the findings for a need."""

    query: str  # the need as given
    registry_matches: list[RegistryMatch]  # your own registry's entries that match the need


def spec_of(result: Findings) -> Spec:
    """Return the spec of the need, for a step that runs after `need_spec.write` (`KeyError`
    before it)."""
    if "spec" not in result:
        raise KeyError("spec")
    return result["spec"]


def missing_sources(result: Findings) -> list[Failure]:
    """Return the sources that could not be searched, wholly or for one query; any makes a query
    unmeasured. The table and the exam share this rule: a `Side` note does not count."""
    return [failure for failure in result["unavailable"] if not isinstance(failure, Side)]


def note_no_model(result: Findings, outcome: Literal["failed", "off"], reason: str) -> None:
    """Note that the model did not answer: the state, and the line for the reader."""
    result["model_state"] = ModelState(outcome, reason)
    result["model"] = f"model unavailable: {reason}"


def model_answered(result: Findings) -> bool:
    """Tell whether the model's queries and names went into this result."""
    return (state := result.get("model_state")) is not None and state.outcome == "answered"


def model_failed(result: Findings) -> bool:
    """Tell whether the model was wanted but did not answer (turned off is no failure)."""
    return (state := result.get("model_state")) is not None and state.outcome == "failed"


def without_model(result: Findings) -> bool:
    """Tell whether a model had a part in this search but gave no answer: it failed or is off."""
    return "model_state" in result and not model_answered(result)


def judge_gap(judged: int, pool_length: int) -> list[str]:
    """Return the reason "judge 36/46" if the judge did not look at the whole pool, else none."""
    return [f"judge {judged}/{pool_length}"] if judged < pool_length else []


def reasons_of(result: Result) -> list[str]:
    """Return the reasons that the search stored; every view and the exit code read them here, so
    they always agree. A result that no search finished is judged now."""
    stored = result.get("incomplete_reasons")
    return incomplete_reasons(result) if stored is None else stored


def incomplete_reasons(result: Result) -> list[str]:
    """Return why the result is incomplete; empty means complete. The caller can then tell "none"
    from "not checked": this goes to the table header, the JSON and the exit code. Finding
    candidates does not make a result complete. The reasons, in this order:

    - what the search added itself (`extra_incomplete`): GitHub allowance used up, a non-English
      query without the model;
    - GitHub search, one of its variants or a requested model sub-query was unavailable;
    - the model was wanted but did not answer (turning it off is not incomplete);
    - the web search was incomplete;
    - the judge did not see every candidate of its pool, or gave no verdict (unless the
      model did not answer: then there was no spec to judge);
    - there are no candidates and a source was unavailable (`missing_sources`, the exam's rule;
      candidates from extra channels, `extra_channel`, do not count)."""
    missing = missing_sources(result)
    required = [failure for failure in missing if source_of(failure) in REQUIRED]
    reasons = [
        *result.get("extra_incomplete", []),
        *(f"{name} unavailable" for name in labels(required)),
    ]
    if model_failed(result):
        reasons.append(result["model"])
    if (web := result.get("web")) and web.get("incomplete"):
        reasons.append(f"web search incomplete: {web['note']}")
    judge = result.get("judge")
    if judge and judge["verdict"]:  # a verdict, but maybe not on every candidate of the pool
        if coverage := judge.get("coverage"):
            reasons += judge_gap(coverage["judged"], coverage["pool"])
    elif judge and not model_failed(result):
        reasons.append(str(judge["reason"]))
    if not [candidate for candidate in result["candidates"] if not candidate.get("extra_channel")]:
        reasons += [
            f"{name} unavailable"
            for name in labels(failure for failure in missing if failure not in required)
            if name != "web"  # handled above
        ]
    return reasons


def not_found(result: Findings) -> list[str]:
    """Return repositories verified missing on GitHub by HTTP 404 (`owner/name`, lower case, from
    `sources/enrich.py`); they are dropped from the candidates."""
    return result.get("not_found", [])


def merge_notes(result: Findings, extras: Sequence[Findings]) -> None:
    """Merge sub-query notes (for the same failure the first reason wins) and verified-missing sets
    into `result` (the product and the exam baseline share this)."""
    for extra in extras:
        for failure, reason in extra["unavailable"].items():
            result["unavailable"].setdefault(failure, reason)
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


def listed[T: Mapping[str, Any]](rows: list[T], limit: int, judged: bool) -> list[T]:
    """The rows of the short output: the first `limit`, without those that the relevance check
    found no help for the need (`match: no`). If none helps, all of them: a list that says "no" in
    every row tells more than an empty one. A judge's order and labels stand as they are; rows that
    it did not look at are left out."""
    first = rows[:limit]
    if judged:
        return [row for row in first if row.get("judge")] or first
    return [row for row in first if row.get("match") != "no"] or first


def count_line(shown: int, total: int, limit: int) -> str:
    """How many candidates the short output leaves out, and why; empty if none."""
    if shown >= total:
        return ""
    first = min(limit, total)
    why = f"; {first - shown} of the first {first} left out, no help for the need or not judged"
    return f"Top {shown} of {total} candidates{why if first > shown else ''} (--all: every one)"
