"""Pure filter for candidates from the model's web search (`llm/web_search.py`).

The model's schema-valid output is untrusted data. A candidate without a source (an https URL) is
dropped; the name's form is checked against its registry (GitHub `owner/name`, package name);
text goes through `sanitize`. The reason is "the model's words": short, one line, with links and
code characters removed. No link is followed and no text is run. The table section is here too,
so web candidates show separately."""

import re
from collections import Counter
from typing import Any

from builtalready.core.candidate_rows import REPO_NAME
from builtalready.core.output_types import Web
from builtalready.core.safe_text import cell, sanitize
from builtalready.core.selection.ranking import rrf_order

WebCandidate = dict[str, Any]  # name, record, urls, reason (+ after verification: flag, ...)
PACKAGE_NAME = re.compile(r"@?[a-z0-9][\w.-]*(?:/[\w.-]+)*", re.IGNORECASE | re.ASCII)
CODE = re.compile(r"\w+://\S*|\bwww\.\S*|[`$<>{}\[\]\\|;]")  # links and code characters
REASON_MAX = 120  # characters
URL_MAX = 3  # addresses kept per candidate
NAME_MAX = 100  # characters
URL = re.compile(r"https://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?:[/?#]\S*)?")
RECORDS = ("github", "pypi", "npm", "crates", "go", "other")


def _url(raw: object) -> str | None:
    """Return a plain `https://` URL without credentials or port (where it was seen), else None."""
    text = sanitize(raw).strip() if isinstance(raw, str) else ""
    return text if URL.fullmatch(text) else None


def _name(raw: object, record: str) -> str | None:
    """Return a name that fits the registry: GitHub `owner/name`, or a package name (npm scoped
    `@scope/name` and Go module paths included); else None."""
    if not isinstance(raw, str):
        return None
    name = sanitize(raw).strip().removeprefix("https://github.com/").strip("/")
    if record == "github":
        return name if REPO_NAME.fullmatch(name) else None
    return name if PACKAGE_NAME.fullmatch(name) and len(name) <= NAME_MAX else None


def _reason(raw: object) -> str:
    """Return the model's words (unverified): links and code characters removed, one line, at
    most `REASON_MAX` characters. There is no block list: the filter is about form and the text
    stays data."""
    return " ".join(CODE.sub(" ", sanitize(raw)).split())[:REASON_MAX]


def parse(data: dict[str, Any]) -> tuple[list[WebCandidate], dict[str, int]]:
    """Return candidates from schema-valid model output (same names and their URLs merge) and
    drop counts: `no_url` (no valid https URL) and `form` (name does not fit the registry)."""
    dropped = {"no_url": 0, "form": 0}
    candidates: dict[tuple[str, str], WebCandidate] = {}
    for item in data.get("candidates", []):
        record = item.get("registry") if item.get("registry") in RECORDS else "other"
        urls = [url for url in map(_url, item.get("seen_at") or []) if url]
        if not urls:
            dropped["no_url"] += 1
            continue
        if (name := _name(item.get("name"), record)) is None:
            dropped["form"] += 1
            continue
        candidate = candidates.setdefault(
            (record, name.lower()),
            {"name": name, "record": record, "urls": [], "reason": _reason(item.get("why"))},
        )
        candidate["urls"] = list(dict.fromkeys([*candidate["urls"], *urls]))[:URL_MAX]
    return list(candidates.values()), dropped


def _key(candidate: WebCandidate) -> str:
    """The registry and the name: `slugify` on PyPI and on npm are two tools."""
    return f"{candidate['record']}:{candidate['name'].lower()}"


def merge(*families: list[WebCandidate]) -> list[WebCandidate]:
    """Merge the families' candidates into one list: each name of a registry once (URLs
    merge). Names in more lists (families) come first; ties follow RRF (`ranking.rrf_order`; one
    list stays as it is)."""
    result: dict[str, WebCandidate] = {}
    appearances: Counter[str] = Counter()
    for family in families:
        for candidate in family:
            key = _key(candidate)
            appearances[key] += 1
            merged = result.setdefault(key, dict(candidate))
            merged["urls"] = list(dict.fromkeys([*merged["urls"], *candidate["urls"]]))[:URL_MAX]
    order = rrf_order([[_key(candidate) for candidate in family] for family in families])
    return [result[key] for key in sorted(order, key=lambda key: -appearances[key])]


def table_section(web: Web) -> str:
    """Return the section below the result table: verified web candidates, where they were seen
    and their flags."""
    rows = [
        f"| {cell(candidate['name'])} | {cell(', '.join(candidate['urls']))} "
        f"| {cell(candidate.get('reason') or '-')} "
        f"| {cell(', '.join(candidate.get('flag', [])) or '-')} |"
        for candidate in web.get("candidates", [])
    ]
    title = f"Candidates from the web ({cell(web['note'])})"  # `note`: the family that answered
    if not rows:
        return f"{title}: no verified candidate"
    columns = "| candidate | seen at | the model's words (unverified) | note |"
    return "\n".join([title, "", columns, "|---|---|---|---|", *rows])
