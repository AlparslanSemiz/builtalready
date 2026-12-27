"""The spec of a need (pure; schema `data/schemas/spec.json`).

Merges the spec from one model call with the spec the caller gave, lists the assumptions and
builds the judge's conditions. Every condition from the caller has `origin = "stated"`; the model
marks its own as "stated" (the text says it) or "assumed" (it inferred it). Exclusions
(`must_not`) never enter a search (`excluded`); they only eliminate and judge. There is no "for
whom" or "success criterion" field: the tool does not ask and wait, it writes down its
assumptions."""

import re
from typing import Any, Literal

from builtalready.core.judgment.github_facts import BUILD
from builtalready.core.output_types import (
    Assumption,
    AssumptionField,
    Choice,
    ConditionKind,
    SpecCondition,
)
from builtalready.core.output_types import Spec as FinishedSpec

FORMS = ("cli", "library", "service", "action", "app", "any")
FORM_TEXT = {  # the judge's condition, compared with the candidate's text
    "cli": "is a command-line tool",
    "library": "is a library used from code",
    "service": "is a long-running service or server",
    "action": "is a CI action (e.g. a GitHub Action)",
    "app": "is an end-user application",
}
LISTS: tuple[ConditionKind, ConditionKind] = ("must", "must_not")
CHOICES: tuple[Literal["language"], Literal["platform"]] = ("language", "platform")
Spec = dict[str, Any]  # while it is put together, field by field; when done `output_types.Spec`
Condition = dict[str, str]  # kind ("must" | "must_not"), text, origin
# "works offline, without an account"; no other comma, which would be a list
ABSENCE_PART = re.compile(r"\s*([^,]+?)\s*,\s*(?:and\s+)?(without\s+[^,]+?)\s*", re.IGNORECASE)
WORKS_WITHOUT = re.compile(
    r"\s*(?:it\s+)?(?:works?|runs?|usable|can\s+(?:work|run))\s+without\s+(?:an?\s+)?([\w.+#-]+)\s*",
    re.IGNORECASE,
)
NOT = "not: "  # how an exclusion starts where a person or an agent reads it


def empty() -> Spec:
    """Return the spec when nothing is known: any form, no conditions."""
    return {
        "job": "",
        "form": {"value": "any", "origin": "assumed"},
        **{field: {"value": "", "origin": "assumed"} for field in CHOICES},
        **{field: [] for field in (*LISTS, "anchors", "queries", "names")},
    }


def from_input(data: dict[str, Any]) -> Spec:
    """Bring the caller's (partial) spec into schema shape: missing fields empty, string
    conditions as objects, every condition's origin "stated" (what the caller says is never an
    assumption). The schema check is in `need_spec.parse_input`; no type checks here."""
    result = empty()
    if isinstance(data.get("job"), str):
        result["job"] = data["job"]
    for field in ("form", *CHOICES):
        if (given := data.get(field)) is not None:
            value = given.get("value") if isinstance(given, dict) else given
            result[field] = {"value": value, "origin": "stated"}
    for field in LISTS:
        result[field] = [
            {"text": item.get("text") if isinstance(item, dict) else item, "origin": "stated"}
            for item in data.get(field) or []
        ]
    for field in ("anchors", "queries", "names"):
        result[field] = list(data.get(field) or [])
    return result


def split_absences(spec: Spec, limit: int) -> Spec:
    """ "runs with SQLite, without a database server" as two musts: a text proves each in another
    sentence, and one quote for both is rare. "Works without Redis" is the exclusion "requires
    Redis": hardly a text says the first. Only as many as the schema allows."""
    musts: list[Condition] = []
    refused: list[Condition] = []
    for condition in spec["must"]:
        text = condition["text"]
        if isinstance(text, str) and (lacks := WORKS_WITHOUT.fullmatch(text)):
            same = norm(f"requires {lacks[1]}")
            if all(norm(entry["text"]) != same for entry in [*spec["must_not"], *refused]):
                refused.append({**condition, "text": f"requires {lacks[1]}"})
            continue
        parts = ABSENCE_PART.fullmatch(text) if isinstance(text, str) else None
        texts = [parts[1], parts[2]] if parts else [text]
        musts += [{**condition, "text": part} for part in texts]
    if len(musts) > limit or len(spec["must_not"]) + len(refused) > limit:
        return spec
    return {**spec, "must": musts, "must_not": [*spec["must_not"], *refused]}


def is_given(given: Spec, field: str) -> bool:
    """Tell whether the caller gave this field (an empty value counts as not given)."""
    value = given[field]
    if field == "form":  # "any" is the caller's choice too: the model may not assume a form
        return value["origin"] == "stated"
    if field in CHOICES:
        return bool(value["value"])
    return bool(value)


def merge(model: dict[str, Any] | None, given: Spec | None) -> Spec:
    """Merge the model's spec (only queries and names in the old schema) with the caller's. A
    single field the caller gave overrides the model's; lists hold the caller's items first, then
    the model's new ones."""
    result = empty() | {name: value for name, value in (model or {}).items() if name in empty()}
    if given is None:
        return result
    for field in ("job", "form", *CHOICES):
        if is_given(given, field):
            result[field] = given[field]
    for field in (*LISTS, "anchors", "queries", "names"):
        seen = {_identity(field, item) for item in given[field]}
        added = [item for item in result[field] if _identity(field, item) not in seen]
        result[field] = given[field] + added
    return result


def _identity(field: str, item: Any) -> str:
    """What makes two items of a list field the same: the text of a condition, else the string."""
    return norm(item["text"] if field in LISTS else item)


def norm(text: str) -> str:
    """Return the comparison form: lower case, punctuation and marks as single spaces (used for
    repeated conditions and the judge's quote check alike)."""
    return " ".join(re.sub(r"[\W_]+", " ", text.casefold()).split())


def fit_within(spec: Spec, limit: dict[str, int]) -> tuple[Spec, int]:
    """Cut the lists from the end to the schema's limits; return (spec, number of dropped `must`
    and `must_not` conditions). `merge` puts the caller's items first and they cannot exceed the
    limit (`need_spec.parse_input`), so only the model's items are cut, even ones marked
    "stated"."""
    result = {**spec, **{field: spec[field][:size] for field, size in limit.items()}}
    return result, sum(len(spec[name]) - len(result[name]) for name in LISTS if name in limit)


def excluded(spec: Spec) -> list[str]:
    """Return the exclusions' texts (removed from search queries,
    `query_conditions.without_exclusions`)."""
    return [condition["text"] for condition in spec["must_not"]]


def shown(condition: Condition) -> str:
    """Return a condition as the reader sees it. An exclusion says what must not be ("requires
    Docker"), so without `NOT` a tool that keeps it would read "met: requires Docker". Only for
    the output: the judge's prompt and the quote rules read `text`."""
    return (NOT if condition["kind"] == "must_not" else "") + condition["text"]


def _is_also_excluded(choice: Choice, must_not: list[SpecCondition]) -> bool:
    """Tell whether the value is also excluded. For "a Python checker not written in Python" the
    model writes Python as both the wanted language and an exclusion; the explicit exclusion
    wins. A stated value goes only if the exclusion says exactly that: "requires Python 2" does not
    take back "written in Python"."""
    value = re.escape(choice["value"].casefold())
    if choice["origin"] == "stated":
        pattern = rf"\s*(?:(?:{BUILD.pattern}|runs\s+on)\s+)?{value}[\s.]*"
        return any(re.fullmatch(pattern, entry["text"].casefold()) for entry in must_not)
    pattern = rf"(?<!\w){value}(?!\w)"
    return any(re.search(pattern, entry["text"].casefold()) for entry in must_not)


def _is_explained(language: Choice, must: list[SpecCondition]) -> bool:
    """Tell whether a stated must names the language in another way than "written in": a tool that
    must be "usable from Node.js" may be written in Rust."""
    named = re.compile(rf"(?<!\w){re.escape(language['value'].casefold())}(?!\w)")
    texts = [entry["text"].casefold() for entry in must if entry["origin"] == "stated"]
    about = [text for text in texts if named.search(text)]
    return bool(about) and not any(BUILD.search(text) for text in about)


def conditions(spec: FinishedSpec) -> list[Condition]:
    """Return the judge's conditions with their origins: musts, form (unless "any"), language,
    platform, exclusions. A condition that comes twice ("written in Python" as a must and as the
    language) stands once, with the later one's facts. Nothing is cut; no spec means no conditions
    (the sentence does not become one condition)."""
    required = [_condition("must", stated) for stated in spec["must"]]
    if (form := spec["form"])["value"] in FORM_TEXT:
        required.append(
            {"kind": "must", "text": FORM_TEXT[form["value"]], "origin": form["origin"]}
        )
    required += _choice_conditions(spec)
    found = required + [_condition("must_not", stated) for stated in spec["must_not"]]
    by_meaning = {(condition["kind"], norm(condition["text"])): condition for condition in found}
    return list(by_meaning.values())


def _condition(kind: ConditionKind, stated: SpecCondition) -> Condition:
    return {"kind": kind, "text": stated["text"], "origin": stated["origin"]}


def _choice_conditions(spec: FinishedSpec) -> list[Condition]:
    """Return the musts for the wanted language and platform, unless the value is also excluded
    or a stated must says how the language matters (`_is_explained`).
    They carry `field` and `value` besides the text."""
    found = []
    choices = (
        ("language", spec["language"], "written in {}"),
        ("platform", spec["platform"], "runs on {}"),
    )
    for field, choice, wording in choices:
        if not choice["value"] or _is_also_excluded(choice, spec["must_not"]):
            continue
        if field == "language" and _is_explained(choice, spec["must"]):
            continue
        found.append(
            {
                "kind": "must",
                "text": wording.format(choice["value"]),
                "origin": choice["origin"],
                "field": field,
                "value": choice["value"],
            }
        )
    return found


def assumptions(spec: Spec, job_stated: bool = False) -> list[Assumption]:
    """Return what the model assumed (`assumptions` in `--json`): its reading of the job (unless
    the caller gave it), form, language, platform, musts and exclusions; each {"field", "text"}."""
    result: list[Assumption] = []
    if spec["job"] and not job_stated:
        result.append({"field": "job", "text": spec["job"]})
    choices: tuple[AssumptionField, ...] = ("form", *CHOICES)
    for field in choices:
        choice = spec[field]
        if choice["origin"] == "assumed" and choice["value"] not in ("", "any"):
            result.append({"field": field, "text": choice["value"]})
    for field in LISTS:
        for condition in spec[field]:
            if condition["origin"] != "stated":
                result.append({"field": field, "text": condition["text"]})
    return result


LABEL = {"job": "job", "form": "form", "language": "language", "platform": "platform",
         "must": "must", "must_not": "must not", "note": "note"}  # fmt: skip


def assumptions_line(assumed: list[Assumption]) -> str:
    """Return the one line above the table; empty if nothing was assumed."""
    if not assumed:
        return ""
    return "Assumed: " + "; ".join(f"{LABEL[entry['field']]}: {entry['text']}" for entry in assumed)
