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

from builtalready.core import proof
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
               "dependents", "moved_to", "judge", "evidence", "listed_in",
               "advisories")  # fmt: skip
FREE = re.compile(r"[\\|\[\]()<>`]")  # Markdown and HTML marks in free text
ADDRESS_ESCAPES = str.maketrans({char: f"%{ord(char):02X}" for char in " ()<>[]`|\\"})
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
    shown = {field: result[field] for field in RESULT_FIELDS if field in result}
    if not models(result):
        shown.pop("models", None)
    candidates = [
        {field: candidate[field] for field in JSON_FIELDS if field in candidate}
        for candidate in result["candidates"]
    ]
    return sanitize_data(shown | {"candidates": candidates})


def models(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the model families to show (recorded by `llm/routing.py`) if more than one model
    step ran or a family failed; None if only the suggestion answered (the model line names it)."""
    families = result.get("models") or {}
    return families if set(families) - {"suggestion"} else None


def incomplete_reasons(result: dict[str, Any]) -> list[str]:
    """Return why the result is incomplete (empty means complete). Reasons: GitHub search or one
    of its variants was unavailable or partial; a requested model sub-query was unavailable; the
    model was wanted but unavailable (turning it off is not incomplete); the judge gave no
    verdict or did not see every candidate of its pool ("judge 36/46"); with no candidates, a
    source was unavailable (`coverage.source_note`, the exam's rule; candidates from extra
    channels, `extra_channel`, do not count). Reasons the search added (`extra_incomplete`: GitHub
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
    if model.startswith("model unavailable") and "off" not in model:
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
    absent = {
        *not_found(result),
        *(repo for sub_result in extras for repo in not_found(sub_result)),
    }
    result["not_found"] = sorted(absent)


def drop_not_found(result: dict[str, Any]) -> None:
    """Drop verified-missing repositories from `result["candidates"]` (merged sub-queries
    included)."""
    absent = set(not_found(result))
    result["candidates"] = [
        candidate
        for candidate in result["candidates"]
        if str(candidate["name"]).lower() not in absent
    ]


def _row(candidate: Candidate, judged: bool) -> str:
    """Return a candidate row: name, description and source labels are free text (`free_text`),
    other cells go through `cell`."""
    values = (
        _link(candidate["name"], candidate["url"]),
        free_text(short_description(candidate)),
        *(cell(_metric(candidate, field)) for field in METRICS),
        cell(candidate.get("quality_notes", "")),
        free_text(", ".join(candidate["sources"])),
        cell(candidate.get("in_registry", "")),
        *([cell(candidate.get("judge", ""))] if judged else []),
    )
    return "| " + " | ".join(values) + " |"


def _link(name: str, link: str) -> str:
    """Return the name as a link (plain without a link); the name is free text."""
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def _metric(candidate: Candidate, field: str) -> object:
    """Return a metric cell; usage also shows the number of hub lists ("N lists")."""
    value = candidate.get(field, "?")
    return (
        f"{value} · {candidate['listed_in']} lists"
        if field == "usage" and candidate.get("listed_in")
        else value
    )


def _footer(result: dict[str, Any], attributions: list[str]) -> list[str]:
    absent = not_found(result)
    rows = [
        "",
        "`?`: not checked or not given by the source; `none`: the source returned nothing.",
        "Sources checked: " + cell(", ".join(result["sources_checked"]) or "none"),
        *attributions,
        "Also checked (neighbor topics): "
        + cell(", ".join(f"topic:{topic}" for topic in result.get("neighbors", [])) or "none"),
    ]
    rows += [cell(result["model"])] if result.get("model") else []
    rows += [models_line(families)] if (families := models(result)) else []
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


def models_line(families: dict[str, Any]) -> str:
    """Return one line with the model family that answered each step and why others failed."""
    row = "Models: " + " · ".join(
        f"{name} {families[step]}" for step, name in STEPS if step in families
    )
    if failed := families.get("failed"):
        row += " · failed: " + "; ".join(
            f"{name} ({failed[step]})" for step, name in STEPS if step in failed
        )
    return cell(row)


def _evidence(result: dict[str, Any]) -> list[str]:
    """Return the quotes behind the verdict on the first judged candidate."""
    name = ((result.get("judge") or {}).get("details") or {}).get("candidate")
    entries = next(
        (item.get("evidence", []) for item in result["candidates"] if item["name"] == name), []
    )
    return ["", f"Evidence for {cell(name)}:", *proof.lines(entries)] if entries else []


def table(result: dict[str, Any], attributions: list[str], everything: bool = False) -> str:
    """Return the Markdown table (first `SHOWN` candidates, all with `everything`) with checked
    and unavailable sources below; `attributions` are data source credit lines. An incomplete
    result starts with "INCOMPLETE RESULT: …"."""
    reasons = incomplete_reasons(result)
    rows = [f"INCOMPLETE RESULT: {cell('; '.join(reasons))}", ""] if reasons else []
    rows += [f"Query: {cell(result['query'])}"]
    if matches := result["registry_matches"]:
        rows += ["", "In your registry:"]
        rows += [
            f"- {cell(entry['status'])}: [{cell(entry['name'])}]({cell(entry['url'])}) "
            f"{cell(entry['note'])}"
            for entry in matches
        ]
    candidates = result["candidates"] if everything else result["candidates"][:SHOWN]
    if assumed := assumptions_line(result.get("assumptions") or []):  # write it, do not ask
        rows += ["", cell(assumed)]
    judged = "judge" in result  # verdict line and judge column
    rows += ["", summary_line(result["judge"])] if judged else []
    rows += _evidence(result)
    columns = (*COLUMNS, "judge") if judged else COLUMNS
    rows += ["", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    rows += [_row(candidate, judged) for candidate in candidates] or [
        "| (no candidates) |" + " |" * (len(columns) - 1)
    ]
    if len(candidates) < len(result["candidates"]):
        shown, total = len(candidates), len(result["candidates"])
        rows.append(f"\nTop {shown} / {total} candidates; for all of them: --all or --json")
    if unverified := result.get("unverified"):  # only verified candidates get a slot
        rows.append(UNVERIFIED + ", ".join(_link(item["name"], item["url"]) for item in unverified))
    web = [f"\n{table_section(result['web'])}"] if "web" in result else []  # web candidates
    return "\n".join(rows + _footer(result, attributions) + web)
