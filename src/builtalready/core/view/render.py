"""The Markdown table of a result (pure); the JSON is in `json_view`, the list for a terminal in
`terminal`.

By default the first `TABLE_ROWS` candidates (all with `--all`), each with the source's own short
description (no new request). Repositories missing on
GitHub (a 404 for a repository a package, HN or a list pointed to) are dropped from the candidates
(`result.drop_not_found`); only their count is printed, other errors stay as lines. The decision
uses the structured HTTP status: the verified-missing set `result["not_found"]` is kept apart from
the notes in `unavailable`. Order and candidate set come from `search/pipeline.py` and do
not change here."""

import re
from collections.abc import Sequence

from builtalready.core.candidate import Candidate
from builtalready.core.failures import Side, shown
from builtalready.core.install import ownership
from builtalready.core.judgment import github_facts, proof
from builtalready.core.judgment.summary import coverage_line, eliminated_line, summary_lines
from builtalready.core.need import defaults, query_conditions
from builtalready.core.need.spec_rules import assumptions_line
from builtalready.core.output_types import Models, Package
from builtalready.core.result import (
    FIRST_ROWS,
    TABLE_ROWS,
    Result,
    count_line,
    listed,
    not_found,
    reasons_of,
    without_model,
)
from builtalready.core.safe_text import cell, free_text, sanitize
from builtalready.core.selection import exclusions
from builtalready.core.selection.web_candidates import table_section
from builtalready.core.texts.package_records import usage_text
from builtalready.core.wording import counted

DESCRIPTION_LIMIT = 70  # characters
METRIC_COLUMNS = {  # field of a candidate -> column header, in table order; "?" when unknown
    "stars": "stars",
    "last_push": "last push",
    "last_release": "last release",
    "license": "license",
    "usage": "usage",
    "open_issues": "open issues + PRs",
    "owner": "owner",
    "scorecard": "scorecard",
}
COLUMNS = ("candidate", "what it does", *METRIC_COLUMNS.values())
COLUMNS += ("quality notes", "sources", "in registry")
FITS = {"yes": "likely, by its description", "part": "a part", "no": "no"}  # `match`; else "?"
ADDRESS_ESCAPES = str.maketrans({char: f"%{ord(char):02X}" for char in " ()<>[]`|\\"})
STEPS = (  # model steps, in order
    ("suggestion", "suggestion"),
    ("relevance", "relevance check"),
    ("web", "web"),
    ("judge", "judge"),
)
UNCHECKED = (
    "Not checked{1}: {0} (a quick search reads names and descriptions); a deep search (`--deep`) "
    "looks for proof."
)
UNCHECKED_BY_JUDGE = "Conditions in the need were not checked (the judge gave no verdict)."
NO_CATALOG = "no catalog on this machine"  # the start of what a source without its file says
MISSING_CATALOG = (
    "There is no local catalog on this machine, so good tools can be missing here. Build it once "
    "(about 1.3 GB): builtalready setup"
)
LONG_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+")
FEW_DIGITS = 10  # below it one decimal: 3.6M, 44M
FEW_STARS, FEW_USES = 20, 1_000  # below both, a tool is a try-out
WELL_KNOWN = 5000  # stars
DEPENDED_ON = 5_000
MUCH_USED = 1_000_000  # downloads a month
NO_MODEL = (
    "No model took part, so this list is much weaker, above all for a whole sentence: try two or "
    "three keywords."
)
NO_WHOLE = (
    "No candidate does the whole job, going by names and descriptions. Take parts, or ask again "
    "in other words before you build."
)
UNVERIFIED = (
    "\nFrom extra channels, unverified (network, quota or not on GitHub; not in the list): "
)
UNRESOLVED = (
    "\nNamed by the model, not among the candidates (not checked; look one up: builtalready NAME): "
)


def address_cell(address: object) -> str:
    """Return a Markdown link target: `sanitize` with link-breaking characters percent-encoded."""
    return sanitize(address).translate(ADDRESS_ESCAPES)


def unchecked_line(result: Result) -> str:
    """Return the line that says why nobody checked the stated conditions; empty if they were
    checked or there are none."""
    if "conditions_checked" not in result:
        return ""
    if "judge" in result:
        return UNCHECKED_BY_JUDGE
    if not (phrases := unchecked(result)):
        return ""
    # read from the wording of the need: there can be more
    return UNCHECKED.format(phrases, "" if result.get("spec") else ", for example")


def unchecked(result: Result) -> str:
    """What nobody checked, in the words of the need."""
    spec = result.get("spec") or {}
    # a model has split the need into conditions: "with status page" is one of them
    is_split = any(entry.get("origin") != "assumed" for entry in spec.get("must", []))
    phrases = [] if is_split else query_conditions.stated(result.get("query", ""))
    for field, form in (("must", "{}"), ("must_not", "not: {}")):  # `--must` of the call
        phrases += [
            form.format(entry["text"])
            for entry in spec.get(field, [])
            if entry.get("origin") != "assumed"
        ]
    phrases = list(dict.fromkeys(phrases))
    if phrases and not (phrases := [one for one in phrases if not _is_about_license(one)]):
        return ""  # `license_notes` compares each license with them
    return ", ".join(f'"{free_text(phrase)}"' for phrase in phrases) or "the conditions in the need"


def _is_about_license(phrase: str) -> bool:
    return github_facts.license_state(phrase.removeprefix("not: "), "must", "MIT") is not None


def no_catalog_line(result: Result) -> str:
    """Return the line that says that the search ran without the local catalog, else ""."""
    reasons = result.get("not_applicable", {}).values()
    return MISSING_CATALOG if any(why.startswith(NO_CATALOG) for why in reasons) else ""


def no_model_line(result: Result) -> str:
    """Return the line that says that no model took part in a search that needs one, else ""."""
    return NO_MODEL if without_model(result) else ""


def no_whole_line(result: Result) -> str:
    """Return the line that says that no candidate does the whole job, else "". After the relevance
    check only: a judge has its verdict."""
    matches = {candidate["match"] for candidate in result["candidates"] if "match" in candidate}
    if not matches or "judge" in result:
        return ""
    found = [row for row in result["candidates"] if row.get("match") == "yes"]
    whole = [row for row in found if not row.get("archived")]
    if found and not whole:
        names = ", ".join(row["name"] for row in found[:3])
        return f"Only archived tools do the whole job: {names}. The ones shown do a part of it."
    first = next(iter(whole), {})
    if first.get("license") == "none" and not any(map(is_solid, whole)):
        if licensed := [row["name"] for row in whole if row.get("license") != "none"]:
            return (
                f"No first pick: {first['name']} has no license, so nobody may reuse it, and "
                f"hardly anybody uses {', '.join(licensed[:3])}."
            )
        names = ", ".join(row["name"] for row in whole[:3])
        return f"Only tools without a license do the whole job, so nobody may reuse them: {names}."
    return "" if whole else NO_WHOLE


def is_solid(row: Candidate) -> bool:
    """May it stand first? Code without a license cannot be reused, and a tool with a handful of
    stars that nobody uses is a try-out; if nothing else does the job, it still stands there."""
    stars = row.get("stars")
    has_stars = isinstance(stars, int) and stars >= FEW_STARS
    known = has_stars or (row.get("monthly_downloads") or 0) >= FEW_USES
    return known and row.get("license") not in ("none", None)


def is_well_known(row: Candidate) -> bool:
    """Tell whether many know the tool: `WELL_KNOWN` stars, `MUCH_USED` downloads or as many
    `DEPENDED_ON` dependents (a Go module has no count of downloads)."""
    if (row.get("dependents") or 0) >= DEPENDED_ON:
        return True
    stars, downloads = row.get("stars"), row.get("monthly_downloads")
    return (isinstance(stars, int) and stars >= WELL_KNOWN) or (downloads or 0) >= MUCH_USED


def archived_line(result: Result) -> str:
    """Return the line that names well-known archived tools that stand behind the shown rows, else
    "": a reader who knows the tool would think it was missed (MinIO)."""
    hidden = [
        f"{sanitize(row['name'])} ({row['stars']:,} stars)"
        for row in result["candidates"][FIRST_ROWS:]
        if row.get("archived") and row.get("match") in ("yes", "part") and is_well_known(row)
    ]
    return f"Archived, so not among the first: {', '.join(hidden[:3])}" if hidden else ""


def not_asked_line(result: Result) -> str:
    """Return the note of a search that was read as one for a name, else "": it explains the list,
    so it stands above it."""
    return "" if "model_state" in result else cell(result.get("model") or "")


def hints(result: Result) -> list[str]:
    """Return what the reader should know before the list."""
    lines = (
        sanitize(result.get("read_as", "")),
        no_catalog_line(result),
        no_model_line(result),
        not_asked_line(result),
        no_whole_line(result),
        archived_line(result),
        excluded_line(result),
    )
    return [line for line in lines if line]


def excluded_line(result: Result) -> str:
    """Return what was read as excluded: a tool that is missing for this reason was not missed."""
    names = sorted(exclusions.excluded(result))
    kept = [name for name in names if name in result.get("still_searched", [])]
    still = f". Still a search word, not recognized as the name of a tool: {', '.join(kept)}"
    return (
        f"Read as excluded: {sanitize(', '.join(names) + (still if kept else ''))}" if names else ""
    )


def models(result: Result) -> Models | None:
    """Return the model families to show (recorded by `llm/routing.py`) if more than one model
    step ran or a family failed; None if only the suggestion answered (the model line names it)."""
    families = result.get("models")
    return families if families and set(families) - {"suggestion", "relevance"} else None


def short_description(candidate: Candidate) -> str:
    """Return the description on one line, cut to `DESCRIPTION_LIMIT` characters; "?" if none."""
    text = " ".join(str(candidate.get("description") or "").split())
    if not text or text == "?":
        return "?"
    return text if len(text) <= DESCRIPTION_LIMIT else text[: DESCRIPTION_LIMIT - 1] + "…"


def _row(candidate: Candidate, judged: bool, checked: bool) -> str:
    """Return a candidate row: name, description and source labels are free text (`free_text`),
    other cells go through `cell`."""
    values = (
        _link(candidate["name"], candidate["url"]),
        *([FITS.get(candidate.get("match", ""), "?")] if checked else []),
        free_text(short_description(candidate)),
        *(cell(metric(candidate, field)) for field in METRIC_COLUMNS),
        cell(
            ", ".join(filter(None, [_fork(candidate), str(candidate.get("quality_notes") or "")]))
        ),
        free_text(", ".join(candidate["sources"])),
        free_text(candidate.get("in_registry", "")),  # a note of the project's files
        *([free_text(candidate.get("judge", ""))] if judged else []),
    )
    return "| " + " | ".join(values) + " |"


def _fork(candidate: Candidate) -> str:
    return f"fork of {parent}" if (parent := candidate.get("fork_of")) else ""


def _link(name: str, link: str) -> str:
    """Return the name as a link (plain without a link); the name is free text."""
    return f"[{free_text(name)}]({address_cell(link)})" if link else free_text(name)


def metric(candidate: Candidate, field: str) -> object:
    """Return a metric cell; usage also shows the number of hub lists ("N lists", "1 list")."""
    if field != "usage":
        return candidate.get(field, "?")
    lists = candidate.get("listed_in")
    return usage(candidate) + (f" · {counted(lists, 'list')}" if lists else "")


def _is_main(package: str, repo: str) -> bool:
    """Is the package called like its repository or owner?"""
    parts = {part.lower() for part in repo.split("/")}
    return package.lower().rsplit("/", 1)[-1] in parts


def short_numbers(text: str) -> str:
    """ "3,559,974/month" as "3.6M/month": a list is compared, not added up."""
    return LONG_NUMBER.sub(lambda found: _short_number(int(found[0].replace(",", ""))), text)


def _short_number(number: int) -> str:
    for size, letter in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if number >= size:
            value = number / size
            return f"{value:.1f}{letter}" if value < FEW_DIGITS else f"{value:.0f}{letter}"
    return str(number)


def usage(candidate: Candidate) -> str:
    """The use as text (`_counted`); "0 dependents" of one registry says nothing about a project
    that publishes in eight (Packagist, while PyPI has a million downloads)."""
    text = _counted(candidate)
    registries = {package["manager"] for package in candidate.get("packages") or []}
    if text.startswith("0 dependents") and len(registries) > 1:
        return "? (only one of its packages was counted)"
    return text


def _counted(candidate: Candidate) -> str:
    """Return the downloads and dependents as text. It is made from the counts each time, so it
    always agrees with them, whichever source gave them. It names the package that was counted if
    `packages` does not list it (another module of a large project, or an older name), or if no
    package is known and it is not called like the repository."""
    counted_name = str((candidate.get("package") or ("",))[0])
    listed = candidate.get("packages") or []
    same = any(
        ownership.is_same_package(package["manager"], package["name"], counted_name)
        for package in listed
    )
    text = usage_text(
        candidate.get("monthly_downloads"),
        candidate.get("dependents"),
        candidate.get("total_downloads"),
    )
    owner = candidate.get("downloads_of") or ""
    if " " in owner and candidate.get("monthly_downloads") is not None:
        return f"{text} (downloads counted for {sanitize(owner)})"  # `ecosystems`: "npm esbuild"
    system, main = candidate.get("ecosystem"), ownership.installed(candidate)
    if same and main and system and main["manager"] != system:
        return f"{text} (counted for {sanitize(f'{system} {counted_name}')})"  # crate, not PyPI
    if same or not counted_name or text == "?":
        first = listed[0] if listed and text != "?" else None
        is_part = first and first.get("one_of_several") and first["name"] == counted_name
        others = [one for one in listed[1:] if one["manager"] == system]
        is_part = is_part or bool(others and first and first["name"] == counted_name)
        is_part = is_part or bool(
            first and ownership.is_other_name(counted_name, candidate["name"])
        )
        is_part = is_part or _says_little(candidate)
        is_part = is_part or (system == "go" and first and first["name"] != counted_name)
        # `@dnd-kit/react`, not all of dnd-kit
        left = ", an outdated package" if first and _is_outdated(listed, counted_name) else ""
        return f"{text} (of {sanitize(counted_name)}{left})" if is_part or left else text
    if _is_main(counted_name, candidate["name"]):
        is_plain = not listed or not main or main["manager"] != system
        return text if is_plain else f"{text} (of {sanitize(counted_name)})"
    if listed and candidate.get("dependents") is None:
        return text
    part = "dependents counted" if candidate.get("downloads_of") else "counted"
    return f"{text} ({part} for {sanitize(counted_name)})"


def _says_little(candidate: Candidate) -> bool:
    """163 downloads a month of czkawka's crate, and 36,000 stars: most get it another way."""
    stars, uses = candidate.get("stars"), candidate.get("monthly_downloads")
    return isinstance(stars, int) and uses is not None and uses * 10 < stars


def _is_outdated(listed: Sequence[Package], counted_name: str) -> bool:
    """Was the counted package left behind by its project (`uptime-kuma` on npm)?"""
    return any(
        "outdated" in package and package["name"].lower() == counted_name.lower()
        for package in listed
    )


def _footer(result: Result, attributions: list[str]) -> list[str]:
    absent = not_found(result)
    rows = [
        "",
        "`?`: not checked or not given by the source; `none`: the source returned nothing.",
        "Sources checked: " + cell(", ".join(result["sources_checked"]) or "none"),
        *attributions,
        "Also checked (related topics): "
        + cell(", ".join(f"topic:{topic}" for topic in result.get("neighbors", [])) or "none"),
    ]
    rows += [cell(result["model"])] if result.get("model") and not not_asked_line(result) else []
    rows += [models_line(families)] if (families := models(result)) else []
    rows += [cell(searches["summary"])] if (searches := result.get("searches")) else []
    rows += [cell(line) for line in unavailable_lines(result)]
    rows += [f"Candidates not found on GitHub (404), dropped: {len(absent)}"] if absent else []
    return rows + [
        "Not applicable (the source rejected the query or is not installed here): "
        f"{cell(name)} ({cell(reason)})"
        for name, reason in result.get("not_applicable", {}).items()
    ]


def unavailable(result: Result) -> dict[str, str]:
    """Return what failed and why, without the repositories that `not_found` already counts."""
    absent = not_found(result)
    return shown(
        {
            failure: reason
            for failure, reason in result["unavailable"].items()
            if not (
                isinstance(failure, Side)
                and failure.topic == "repos"
                and failure.subject.lower() in absent
            )
        }
    )


def unavailable_lines(result: Result) -> list[str]:
    """One line per source and reason: a slow service fails for many candidates at once."""
    groups: dict[tuple[str, str], list[str]] = {}
    for name, reason in unavailable(result).items():
        source, _, subject = name.partition("/")
        groups.setdefault((source, str(reason)), []).append(subject)
    lines = []
    for (source, reason), subjects in groups.items():
        about = f"/{subjects[0]}" if subjects[0] else ""
        more = f" and {len(subjects) - 1} more" if len(subjects) > 1 else ""
        lines.append(f"Unavailable: {source}{about}{more} ({reason})")
    return lines


def models_line(families: Models) -> str:
    """Return one line with the model family that answered each step and why others failed."""
    row = "Models: " + " · ".join(
        f"{name} {families[step]}" for step, name in STEPS if step in families
    )
    if failed := families.get("failed"):
        row += " · failed: " + "; ".join(
            f"{name} ({failed[step]})" for step, name in STEPS if step in failed
        )
    return cell(row)


def readers_line(families: Models) -> str:
    """Which model families read the need, and why others did not answer; the steps are for the
    table."""
    read = dict.fromkeys(str(families[step]) for step, _ in STEPS if step in families)
    who = ", ".join(name for name in read if name != "-")
    said = f"A model read your need: {who} (off with --no-model). " if who else ""
    failed = families.get("failed") or {}
    replaced = all(families.get(step, "-") != "-" for step in failed)
    reasons = dict.fromkeys(part for said in failed.values() for part in str(said).split("; "))
    lead = "It stood in for" if replaced else "Without an answer"
    said += f"{lead}: {'; '.join(reasons)}" if reasons else ""
    return cell(said.strip())


def evidence_lines(result: Result) -> list[str]:
    """Return the quotes behind the verdict on the first judged candidate."""
    name = ((result.get("judge") or {}).get("details") or {}).get("candidate")
    entries = next(
        (item.get("evidence", []) for item in result["candidates"] if item["name"] == name), []
    )
    return ["", f"Evidence for {cell(name)}:", *proof.lines(entries)] if entries else []


def table(
    result: Result, attributions: list[str], everything: bool = False, start: Sequence[str] = ()
) -> str:
    """Return the Markdown table (first `TABLE_ROWS` candidates, all with `everything`) with checked
    and unavailable sources below; `attributions` are data source credit lines, `start` the lines of
    `brief`. An incomplete result starts with "INCOMPLETE RESULT: …"."""
    candidates = (
        result["candidates"]
        if everything
        else listed(result["candidates"], TABLE_ROWS, "judge" in result)
    )
    rows = _above(result)
    rows += ["", *map(cell, start)] if start else []
    rows += ownership.lines(candidates)
    rows += _candidate_rows(candidates, "judge" in result)
    rows += _after_table(result, len(candidates))
    if "judge" in result:
        rows += ["", *filter(None, (eliminated_line(result), coverage_line(result["judge"])))]
    web = [f"\n{table_section(result['web'])}"] if "web" in result else []  # web candidates
    return "\n".join(rows + _footer(result, attributions) + web)


def registry_heading(result: Result) -> str:
    """Whose registry the matches come from: a cloned project can bring its own, and its words must
    not pass for yours."""
    if registry_scope(result) == "project":
        return "In the registry of this project's files (not your own)"
    return "In your registry"


def registry_scope(result: Result) -> str:
    """ "project" if a configuration file of the project names the registry, else "user"."""
    keys = (result.get("defaults") or {}).get("keys") or {}
    return "project" if keys.get("registry") == "project" else "user"


def _above(result: Result) -> list[str]:
    """What stands above the table: warning, query, your registry, conditions, verdict, quotes."""
    reasons = reasons_of(result)
    rows = [f"INCOMPLETE RESULT: {cell('; '.join(reasons))}", ""] if reasons else []
    rows += [f"Query: {cell(result['query'])}"]
    rows += filter(None, (unchecked_line(result), *hints(result)))
    if matches := result["registry_matches"]:
        rows += ["", f"{registry_heading(result)}:"]
        rows += [
            f"- {cell(entry['status'])}: {_link(entry['name'], entry['url'])} "
            f"{free_text(entry['note'])}"
            for entry in matches
        ]
    if "defaults" in result:  # standing conditions of a configuration file took part
        rows += ["", cell(defaults.line(result["defaults"]))]
    if assumed := assumptions_line(result.get("assumptions") or []):  # write it, do not ask
        rows += ["", cell(assumed)]
    rows += ["", *summary_lines(result["judge"])] if "judge" in result else []
    return rows + evidence_lines(result)


def _candidate_rows(candidates: list[Candidate], judged: bool) -> list[str]:
    """The table itself; a judged result has the judge's column, else one that went through the
    relevance check says whether each candidate does the job."""
    checked = not judged and any("match" in candidate for candidate in candidates)
    name, *others = COLUMNS
    columns = (name, *(["does the job"] if checked else []), *others)
    columns += ("judge",) if judged else ()
    header = ["", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    empty = "| (no candidates) |" + " |" * (len(columns) - 1)
    return header + ([_row(candidate, judged, checked) for candidate in candidates] or [empty])


def unverified(result: Result) -> list:
    """The names that could not be checked, without those that became candidates after all."""
    names = {_bare(part) for row in result["candidates"] for part in _names_of(row["name"])}
    return [item for item in result.get("unverified", []) if _bare(item["name"]) not in names]


def unresolved(result: Result) -> list[str]:
    """The names of the model that led to no repository, without those that a candidate gives
    itself: "Fathom Lite. Simple, privacy-focused website analytics"."""
    said = [_bare(str(row.get("description") or "")) for row in result["candidates"]]
    names = result.get("unresolved_names") or []
    return [name for name in names if not any(text.startswith(_bare(name)) for text in said)]


def _names_of(name: str) -> tuple[str, ...]:
    """`TandoorRecipes/recipes` is also known as "Tandoor Recipes"."""
    return (name, *name.split("/")) if "/" in name else (name,)


def _bare(name: str) -> str:
    return re.sub(r"[^\w/]|_", "", name).casefold()


def _after_table(result: Result, shown: int) -> list[str]:
    """How many candidates are hidden, and the names that are not in the table."""
    rows = []
    total = len(result["candidates"])
    if line := count_line(shown, total, TABLE_ROWS):
        rows.append(f"\n{line}")
    if names := unverified(result):  # only verified candidates get a slot
        rows.append(UNVERIFIED + ", ".join(_link(item["name"], item["url"]) for item in names))
    if names := unresolved(result):  # never candidates: search for them by name
        rows.append(UNRESOLVED + ", ".join(free_text(name) for name in names))
    return rows
