"""Local search in package manager indexes (pure; network and cache are in
`sources/homebrew.py`).

The Homebrew formula and cask index sits in the cache. Query terms are searched in names and
descriptions and weighted by how rare they are in the index (IDF), so in a long sentence a
selective term like "container" outweighs a general one like "application". If a formula's GitHub
repository (head, homepage or source URL) resolves, the candidate uses the repository name and
merges with other sources. Being packaged, and the install count, are evidence of use."""

import math
import re

from builtalready.core import parsing, ranking

# weighted relevance threshold (lower for more than three terms); most candidates returned
THRESHOLD, LONG_THRESHOLD, MAX = 0.5, 0.3, 10
BREW = "https://formulae.brew.sh"


def _repo(repo_parse: parsing.RepoResolver, *addresses: object) -> str | None:
    """Return `owner/name` of the first GitHub repository address (`repo_parse` checks the real
    host), or None."""
    return next((repo for repo in map(repo_parse, addresses) if repo), None)


def _number(text: object) -> int:
    """Return an analytics count ("120,345") as an integer, or 0 if it cannot be read."""
    digits = re.sub(r"[,.]", "", str(text))
    return int(digits) if digits.isdigit() else 0


def brew_records(
    formulas: list[dict], casks: list[dict], installs: dict, repo_parse: parsing.RepoResolver
) -> list[list]:
    """Build plain records from formula.json and cask.json: (name, description, repository,
    installs in 30 days, kind). `installs` is {"formula": analytics, "cask": analytics}, each with
    an `items` list; `repo_parse` resolves repository addresses."""
    counts = {
        kind: {
            item.get(kind): _number(item.get("count"))
            for item in (installs.get(kind) or {}).get("items", [])
        }
        for kind in ("formula", "cask")
    }
    records = []
    for formula in formulas:
        urls = formula.get("urls") or {}
        addresses = ((urls.get("head") or {}).get("url"), formula.get("homepage"))
        repo = _repo(repo_parse, *addresses, (urls.get("stable") or {}).get("url"))
        formula_installs = counts["formula"].get(formula["name"], 0)
        records.append(
            [formula["name"], formula.get("desc") or "", repo, formula_installs, "formula"]
        )
    for cask in casks:
        repo = _repo(repo_parse, cask.get("homepage"), cask.get("url"))
        cask_name = " ".join([cask["token"], *(cask.get("name") or [])])
        records.append(
            [cask_name, cask.get("desc") or "", repo, counts["cask"].get(cask["token"], 0), "cask"]
        )
    return records


def _text(record: list) -> str:
    return re.sub(r"[-_/@]", " ", f"{record[0]} {record[1]}").lower()


def search_local(
    records: list[list], term_groups: list[set[str]], max_: int = MAX
) -> list[tuple[float, list]]:
    """Return up to `max_` (relevance, record) pairs whose IDF-weighted relevance passes the
    threshold (`LONG_THRESHOLD` and at least two terms for more than three terms), sorted by
    relevance, then installs."""
    if not term_groups or not records:
        return []
    group_hits = [
        [any(parsing.matched([term], text) for term in group) for group in term_groups]
        for text in map(_text, records)
    ]
    doc_freq = [sum(row[i] for row in group_hits) for i in range(len(term_groups))]
    weights = [math.log((1 + len(records)) / (1 + freq)) for freq in doc_freq]
    total = sum(weights) or 1.0
    is_long = len(term_groups) > 3  # long sentence: lower threshold, but two terms must match
    threshold, minimum = (LONG_THRESHOLD, 2) if is_long else (THRESHOLD, 1)
    found = []
    for record, row in zip(records, group_hits, strict=True):
        relevance = sum(weight for weight, hit in zip(weights, row, strict=True) if hit) / total
        if relevance >= threshold and sum(row) >= minimum:
            found.append((relevance, record))
    found.sort(key=lambda pair: (-pair[0], -pair[1][3]))
    return found[:max_]


def brew_candidate(record: list, rank: int) -> dict:
    """Build a candidate from a local search record: named by its GitHub repository if any (so it
    merges), else by the formula page. Installs are usage evidence (`brew_installs`)."""
    name, description, repo, installs, kind = record
    short = name.split()[0]
    page = f"{BREW}/{kind}/{short}"
    candidate = parsing.empty_candidate(
        *((repo, f"https://github.com/{repo}") if repo else (short, page))
    )
    return candidate | {
        "text": f"{short} {description[: parsing.DESCRIPTION_MAX]}",
        "brew_installs": installs,
        "description": description or "?",
        "packaged_in": [f"brew {kind}"],
        "rrf": ranking.rrf(rank),
    }


def advisory_note(candidate: dict) -> list[str]:
    """Return the warning about known vulnerabilities in the latest release, if there are any."""
    count = len(candidate.get("advisories") or [])
    plural = "y" if count == 1 else "ies"
    return [f"{count} known vulnerabilit{plural} in the latest release"] if count else []


def package_note(candidate: dict) -> list[str]:
    """Return positive evidence for the quality notes: which package manager and how many
    installs ("brew formula: 72.620 installs/30 days"); empty if not packaged."""
    if not candidate.get("packaged_in"):
        return []
    installs = candidate.get("brew_installs")
    count = f": {installs:,} installs/30 days" if installs else ""
    return [f"{', '.join(candidate['packaged_in'])}{count}"]
