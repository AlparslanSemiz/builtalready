"""The Markdown table and `--json` view of a result (pure).

By default the first `SHOWN` candidates (all with `--all` or `--json`), each with a one-line
short description (the source's own text; no new request). Repositories missing on GitHub (a 404
for a repository a package, HN or a list pointed to) are dropped from the candidates
(`drop_not_found`); only their count is printed, other errors stay as lines. The decision uses the
structured HTTP status: the verified-missing set `result["not_found"]` is kept apart from the
free-text notes in `unavailable`. Order and candidate set come from `search/pipeline.py` and do
not change here."""

import re
from typing import Any

from builtalready.core.coverage import source_note
from builtalready.core.parsing import METRICS, Candidate, cell, sanitize, sanitize_data
from builtalready.core.spec_rules import assumptions_line
from builtalready.core.verdict import summary_line
from builtalready.core.web_candidates import table_section

SHOWN, DESCRIPTION_LIMIT = 15, 70
COLUMNS = ("candidate", "what it does", "stars", "last push", "last release", "license", "usage")
COLUMNS += ("open issues", "owner", "scorecard", "quality notes", "sources", "in registry")
REQUIRED = ("github-search", "model-query")  # if unavailable, the result is incomplete
# A `--json` candidate has only these fields; internal ones (`text`, `rrf`, `readme*`,
# `catalog*`; untrusted recipe and README text) never reach the output.
# `listed_in`: how many independent lists in the hub index have the candidate.
# the `--json` contract; docs/json-output.md describes every field (tests compare the two)
RESULT_FIELDS = (
    "query", "candidates", "incomplete", "incomplete_reasons", "sources_checked", "unavailable",
    "not_applicable", "not_found", "unverified", "neighbors", "registry_matches", "model", "models",
    "searches", "spec", "assumptions", "web", "judge",
)  # fmt: skip
JSON_FIELDS = ("name", "url", "description", *METRICS, "quality_notes", "sources", "in_registry",
               "recipes", "language", "topics", "archived", "awesome", "monthly_downloads",
               "dependents", "moved_to", "judge", "listed_in", "advisories")  # fmt: skip
FREE = re.compile(r"[\\|\[\]()<>`]")  # Markdown and HTML marks in free text
ADDRESS_ESCAPES = str.maketrans({k: f"%{ord(k):02X}" for k in " ()<>[]`|\\"})
STEPS = (("suggestion", "suggestion"), ("web", "web"), ("judge", "judge"))  # model steps, in order
UNVERIFIED = (
    "\nFrom extra channels, unverified (network, quota or not on GitHub; not in the list): "
)


def free_text(text: object) -> str:
    """Return a free-text cell (an outside source's name, description, section): `sanitize` with
    `|`, backslash, `[ ] ( ) < >` and backticks escaped, so the cell cannot be a link, image, HTML
    or code. `cell` leaves brackets alone in structured text such as the verdict line."""
    return FREE.sub(r"\\\g<0>", sanitize(text))


def address_cell(address: object) -> str:
    """Return a Markdown link target: `sanitize` with link-breaking characters percent-encoded."""
    return sanitize(address).translate(ADDRESS_ESCAPES)


def json_view(result: dict[str, Any]) -> dict[str, Any]:
    """Return the `--json` object: only the documented fields (`RESULT_FIELDS`, `JSON_FIELDS`),
    every text cleaned by `parsing.sanitize_data`."""
    shown = {k: result[k] for k in RESULT_FIELDS if k in result}
    if not models(result):
        shown.pop("models", None)
    candidates = [{k: a[k] for k in JSON_FIELDS if k in a} for a in result["candidates"]]
    return sanitize_data(shown | {"candidates": candidates})


def models(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the model families to show (recorded by `llm/routing.py`) if more than one model
    step ran or a family failed; None if only the suggestion answered (the model line names it)."""
    m = result.get("models") or {}
    return m if set(m) - {"suggestion"} else None


def incomplete_reasons(result: dict[str, Any]) -> list[str]:
    """Return why the result is incomplete (empty means complete). Reasons: GitHub search or one
    of its variants was unavailable or partial; a requested model sub-query was unavailable; the
    model was wanted but unavailable (turning it off is not incomplete); with no candidates, a
    source was unavailable (`coverage.source_note`, the exam's rule; candidates from extra
    channels, `extra_channel`, do not count). Reasons the search added (`extra_incomplete`: GitHub
    allowance used up, Turkish query without the model) come first. Finding candidates does not
    make a result complete. The caller can tell "none" from "not checked": this goes to the table
    header, the JSON and the exit code."""
    unavailable = result["unavailable"]
    github = [name for name in unavailable if name.split(" (")[0] in REQUIRED]
    reasons = [*result.get("extra_incomplete", []), *(f"{name} unavailable" for name in github)]
    model = result.get("model") or ""
    if model.startswith("model unavailable") and "off" not in model:
        reasons.append(model)
    if (web := result.get("web")) and web.get("incomplete"):
        reasons.append(f"web search incomplete: {web['note']}")
    if not [a for a in result["candidates"] if not a.get("extra_channel")]:
        reasons += [
            f"{name} unavailable"
            for name in unavailable
            if source_note(name) and name not in [*github, "web"]  # web is handled above
        ]
    return reasons


def short_description(candidate: Candidate) -> str:
    """Return the description on one line, cut to `DESCRIPTION_LIMIT` characters; "?" if none."""
    text = " ".join(str(candidate.get("description") or "").split())
    if not text or text == "?":
        return "?"
    return text if len(text) <= DESCRIPTION_LIMIT else text[: DESCRIPTION_LIMIT - 1] + "…"


def not_found(result: dict[str, Any]) -> list[str]:
    """Return repositories verified missing on GitHub by HTTP 404 (`owner/name`, lower case, from
    `sources/enrich.py`); they are dropped from the candidates."""
    return result.get("not_found", [])


def merge(result: dict[str, Any], extras: list[dict[str, Any]]) -> None:
    """Merge sub-query notes (the first one wins) and verified-missing sets into `result` (the
    product and the exam baseline share this)."""
    for extra in extras:
        for name, reason in extra["unavailable"].items():
            result["unavailable"].setdefault(name, reason)
    absent = {*not_found(result), *(y for e in extras for y in not_found(e))}
    result["not_found"] = sorted(absent)


def drop_not_found(result: dict[str, Any]) -> None:
    """Drop verified-missing repositories from `result["candidates"]` (merged sub-queries
    included)."""
    absent = set(not_found(result))
    result["candidates"] = [a for a in result["candidates"] if str(a["name"]).lower() not in absent]


def _row(a: Candidate, judged: bool) -> str:
    """Return a candidate row: name, description and source labels are free text (`free_text`),
    other cells go through `cell`."""
    values = (
        _link(a["name"], a["url"]),
        free_text(short_description(a)),
        *(cell(_metric(a, k)) for k in METRICS),
        cell(a.get("quality_notes", "")),
        free_text(", ".join(a["sources"])),
        cell(a.get("in_registry", "")),
        *([cell(a.get("judge", ""))] if judged else []),
    )
    return "| " + " | ".join(values) + " |"


def _link(name: str, link: str) -> str:
    """Return the name as a link (plain without a link); the name is free text."""
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def _metric(a: Candidate, field: str) -> object:
    """Return a metric cell; usage also shows the number of hub lists ("N lists")."""
    value = a.get(field, "?")
    return f"{value} · {a['listed_in']} lists" if field == "usage" and a.get("listed_in") else value


def _footer(result: dict[str, Any], attributions: list[str]) -> list[str]:
    absent = not_found(result)
    rows = [
        "",
        "`?`: not checked or not given by the source; `none`: the source returned nothing.",
        "Sources checked: " + cell(", ".join(result["sources_checked"]) or "none"),
        *attributions,
        "Also checked (neighbor topics): "
        + cell(", ".join(f"topic:{k}" for k in result.get("neighbors", [])) or "none"),
    ]
    rows += [cell(result["model"])] if result.get("model") else []
    rows += [models_line(m)] if (m := models(result)) else []
    rows += [cell(result["searches"]["summary"])] if result.get("searches") else []
    rows += [
        f"Unavailable: {cell(name)} ({cell(reason)})"
        for name, reason in result["unavailable"].items()
        if name.removeprefix("repos/").lower() not in absent
    ]
    rows += [f"Candidates not found on GitHub (404), dropped: {len(absent)}"] if absent else []
    return rows + [
        "Not applicable (the source rejected the query or is not installed here): "
        f"{cell(name)} ({cell(reason)})"
        for name, reason in result.get("not_applicable", {}).items()
    ]


def models_line(models: dict[str, Any]) -> str:
    """Return one line with the model family that answered each step and why others failed."""
    row = "Models: " + " · ".join(f"{name} {models[a]}" for a, name in STEPS if a in models)
    if failed := models.get("failed"):
        row += " · failed: " + "; ".join(
            f"{name} ({failed[a]})" for a, name in STEPS if a in failed
        )
    return cell(row)


def table(result: dict[str, Any], attributions: list[str], everything: bool = False) -> str:
    """Return the Markdown table (first `SHOWN` candidates, all with `everything`) with checked
    and unavailable sources below; `attributions` are data source credit lines. An incomplete
    result starts with "INCOMPLETE RESULT: …"."""
    missing = incomplete_reasons(result)
    rows = [f"INCOMPLETE RESULT: {cell('; '.join(missing))}", ""] if missing else []
    rows += [f"Query: {cell(result['query'])}"]
    if matches := result["registry_matches"]:
        rows += ["", "In your registry:"]
        rows += [
            f"- {cell(m['status'])}: [{cell(m['name'])}]({cell(m['url'])}) {cell(m['note'])}"
            for m in matches
        ]
    candidates = result["candidates"] if everything else result["candidates"][:SHOWN]
    if assumed := assumptions_line(result.get("assumptions") or []):  # write it, do not ask
        rows += ["", cell(assumed)]
    judged = "judge" in result  # verdict line and judge column
    rows += ["", summary_line(result["judge"])] if judged else []
    column = (*COLUMNS, "judge") if judged else COLUMNS
    rows += ["", "| " + " | ".join(column) + " |", "|" + "---|" * len(column)]
    rows += [_row(a, judged) for a in candidates] or [
        "| (no candidates) |" + " |" * (len(column) - 1)
    ]
    if len(candidates) < len(result["candidates"]):
        shown, total = len(candidates), len(result["candidates"])
        rows.append(f"\nTop {shown} / {total} candidates; for all of them: --all or --json")
    if unverified := result.get("unverified"):  # only verified candidates get a slot
        rows.append(UNVERIFIED + ", ".join(_link(d["name"], d["url"]) for d in unverified))
    web = [f"\n{table_section(result['web'])}"] if "web" in result else []  # web candidates
    return "\n".join(rows + _footer(result, attributions) + web)
