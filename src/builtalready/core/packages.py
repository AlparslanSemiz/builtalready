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
    return next((d for d in map(repo_parse, addresses) if d), None)


def _number(text: object) -> int:
    """Return an analytics count ("120,345") as an integer, or 0 if it cannot be read."""
    digit = re.sub(r"[,.]", "", str(text))
    return int(digit) if digit.isdigit() else 0


def brew_records(
    formulas: list[dict], casks: list[dict], installs: dict, repo_parse: parsing.RepoResolver
) -> list[list]:
    """Build plain records from formula.json and cask.json: (name, description, repository,
    installs in 30 days, kind). `installs` is {"formula": analytics, "cask": analytics}, each with
    an `items` list; `repo_parse` resolves repository addresses."""
    count = {
        kind: {
            i.get(kind): _number(i.get("count"))
            for i in (installs.get(kind) or {}).get("items", [])
        }
        for kind in ("formula", "cask")
    }
    records = []
    for f in formulas:
        urls = f.get("urls") or {}
        addresses = ((urls.get("head") or {}).get("url"), f.get("homepage"))
        repo = _repo(repo_parse, *addresses, (urls.get("stable") or {}).get("url"))
        built = count["formula"].get(f["name"], 0)
        records.append([f["name"], f.get("desc") or "", repo, built, "formula"])
    for c in casks:
        repo = _repo(repo_parse, c.get("homepage"), c.get("url"))
        its_name = " ".join([c["token"], *(c.get("name") or [])])
        records.append(
            [its_name, c.get("desc") or "", repo, count["cask"].get(c["token"], 0), "cask"]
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
    match = [
        [any(parsing.matched([t], m) for t in k) for k in term_groups] for m in map(_text, records)
    ]
    df = [sum(e[i] for e in match) for i in range(len(term_groups))]
    weight = [math.log((1 + len(records)) / (1 + d)) for d in df]
    total = sum(weight) or 1.0
    long = len(term_groups) > 3  # long sentence: lower threshold, but two terms must match
    threshold, minimum = (LONG_THRESHOLD, 2) if long else (THRESHOLD, 1)
    found = []
    for record, e in zip(records, match, strict=True):
        relevance = sum(w for w, existing in zip(weight, e, strict=True) if existing) / total
        if relevance >= threshold and sum(e) >= minimum:
            found.append((relevance, record))
    found.sort(key=lambda b: (-b[0], -b[1][3]))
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
