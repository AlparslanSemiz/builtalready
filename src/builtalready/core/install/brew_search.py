"""Local search in package manager indexes (pure; network and cache are in
`sources/registries/homebrew.py`).

The Homebrew formula and cask index sits in the cache. Query terms are searched in names and
descriptions and weighted by how rare they are in the index (IDF), so in a long sentence a
selective term like "container" outweighs a general one like "application". If a formula's GitHub
repository (head, homepage or source URL) resolves, the candidate uses the repository name and
merges with other sources. Being packaged, and the install count, are evidence of use.

Many formulas build from a registry package (`registry.npmjs.org/likec4/-/likec4-1.0.tgz`) and name
only the project's own site: the record keeps that package (`source_package`). A repository row
whose confirmed package it is installs with the formula, and the formula's own row leaves
(`one_row`, quick search only). A formula's homepage is no such evidence: sibling repositories
share one (all of `CycloneDX/*` give cyclonedx.org)."""

import math
import re
import urllib.parse
from typing import NamedTuple

from builtalready.core import candidate_rows, word_match
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.output_types import Manager, Package
from builtalready.core.safe_text import sanitize
from builtalready.core.selection import ranking

THRESHOLD = 0.5  # least weighted relevance (0-1) of a hit
LONG_THRESHOLD = 0.3  # the same for a query of more than three terms
MAX = 10  # most candidates returned
BREW = "https://formulae.brew.sh"
NPM = "https://www.npmjs.com/package"
SDIST = re.compile(r"(.+)-\d[^-/]*\.(?:tar\.gz|tar\.bz2|zip)")  # name-version, version last
VERSION_END = re.compile(r"-\d[\w.]*$")  # `foo-1.0.0` of `foo-1.0.0-1.tar.gz`: no clear name
BUILT_FROM = ("npm", "pypi", "cargo")


class BrewRecord(NamedTuple):
    """A formula or cask of the index. The cache file holds it as a list in this order, so a new
    field needs a new file name (`homebrew.INDEX`)."""

    name: str  # of a cask: its token, then its display names
    description: str
    repo: str | None  # GitHub `owner/name`
    installs: int  # in 30 days
    kind: str  # "formula" or "cask"
    source: str | None  # the registry package a formula is built from (`source_package`)
    license: str = ""  # SPDX; only formulas state it
    deprecated: bool = False  # Homebrew will remove it

    @property
    def token(self) -> str:
        """The name that `brew install` takes."""
        return self.name.split()[0]


def _repo(repo_parse: candidate_rows.RepoResolver, *addresses: object) -> str | None:
    """Return `owner/name` of the first GitHub repository address (`repo_parse` checks the real
    host), or None."""
    return next((repo for repo in map(repo_parse, addresses) if repo), None)


def _number(text: object) -> int:
    """Return an analytics count ("120,345") as an integer, or 0 if it cannot be read."""
    digits = re.sub(r"[,.]", "", str(text))
    return int(digits) if digits.isdigit() else 0


def _sdist_name(file: str) -> str | None:
    """The package name of a PyPI source file, or None when it is not clear (a wrong name is
    worse than none)."""
    found = SDIST.fullmatch(file)
    return found.group(1) if found and not VERSION_END.search(found.group(1)) else None


def source_package(url: object) -> str | None:
    """The registry package (`manager:name`, the name as the registry compares it) whose release
    file a formula builds from, or None: an npm tarball, a PyPI source file or a crate."""
    try:
        parts = urllib.parse.urlsplit(url) if isinstance(url, str) else None
    except ValueError:
        return None
    if parts is None or parts.scheme != "https":
        return None
    path = urllib.parse.unquote(parts.path)
    host, segments = parts.hostname, path.strip("/").split("/")
    if host == "registry.npmjs.org":
        end = 2 if segments[0].startswith("@") else 1  # a scoped name has two parts
        is_tarball = len(segments) == end + 2 and segments[end] == "-"
        return "npm:" + "/".join(segments[:end]).lower() if is_tarball else None
    if host in ("files.pythonhosted.org", "pypi.io", "pypi.org") and segments[0] == "packages":
        name = _sdist_name(segments[-1])
        return f"pypi:{ownership.normal('pypi', name)}" if name else None
    if host == "static.crates.io" and segments[0] == "crates" and len(segments) == 3:
        return f"cargo:{segments[1].lower()}"
    return None


def brew_records(
    formulas: list[dict], casks: list[dict], installs: dict, repo_parse: candidate_rows.RepoResolver
) -> list[BrewRecord]:
    """Build the records from formula.json and cask.json. `installs` is {"formula": analytics,
    "cask": analytics}, each with an `items` list; `repo_parse` resolves repository addresses."""
    counts = {kind: _install_counts(installs, kind) for kind in ("formula", "cask")}
    return [
        *(_formula_record(entry, counts["formula"], repo_parse) for entry in _offered(formulas)),
        *(_cask_record(entry, counts["cask"], repo_parse) for entry in _offered(casks)),
    ]


def _offered(entries: list[dict]) -> list[dict]:
    """Without the disabled ones: `brew install` refuses them."""
    return [entry for entry in entries if not entry.get("disabled")]


def _install_counts(installs: dict, kind: str) -> dict[str, int]:
    """Formula or cask name -> installs, from the analytics of one kind."""
    items = (installs.get(kind) or {}).get("items", [])
    return {item.get(kind): _number(item.get("count")) for item in items}


def _formula_record(
    formula: dict, counts: dict[str, int], repo_parse: candidate_rows.RepoResolver
) -> BrewRecord:
    urls = formula.get("urls") or {}
    head = (urls.get("head") or {}).get("url")
    stable = (urls.get("stable") or {}).get("url")
    repo = _repo(repo_parse, head, formula.get("homepage"), stable)
    name, description = formula["name"], formula.get("desc") or ""
    return BrewRecord(
        name,
        description,
        repo,
        counts.get(name, 0),
        "formula",
        source_package(stable),
        formula.get("license") or "",
        bool(formula.get("deprecated")),
    )


def _cask_record(
    cask: dict, counts: dict[str, int], repo_parse: candidate_rows.RepoResolver
) -> BrewRecord:
    repo = _repo(repo_parse, cask.get("homepage"), cask.get("url"))
    token, description = cask["token"], cask.get("desc") or ""
    name = " ".join([token, *(cask.get("name") or [])])
    return BrewRecord(name, description, repo, counts.get(token, 0), "cask", None)


def _text(record: BrewRecord) -> str:
    return re.sub(r"[-_/@]", " ", f"{record.name} {record.description}").lower()


def search_local(
    records: list[BrewRecord], term_groups: list[set[str]], limit: int = MAX
) -> list[tuple[float, BrewRecord]]:
    """Return up to `limit` (relevance, record) pairs whose IDF-weighted relevance passes the
    threshold (`LONG_THRESHOLD` and at least two terms for more than three terms), sorted by
    relevance, then installs."""
    if not term_groups or not records:
        return []
    group_hits = [
        [any(word_match.matched([term], text) for term in group) for group in term_groups]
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
    found.sort(key=lambda pair: (-pair[0], -pair[1].installs))
    return found[:limit]


def brew_candidate(record: BrewRecord, rank: int) -> Candidate:
    """Build a candidate from a local search record: named by its GitHub repository if any (so it
    merges), else by the formula page. Installs are usage evidence (`brew_installs`)."""
    if record.repo:
        name, page = record.repo, f"https://github.com/{record.repo}"
    else:
        name, page = record.token, f"{BREW}/{record.kind}/{record.token}"
    row = candidate_rows.empty_candidate(name, page)
    if record.license:
        row["license"] = record.license
    if not record.repo:  # nobody else will look for its package
        manager: Manager = "brew" if record.kind == "formula" else "brew --cask"
        row["packages"] = [{"manager": manager, "name": record.token, "confirmed_by": "homebrew"}]
        if record.deprecated:
            row["package_status"] = "deprecated"
    return {
        **row,
        "text": f"{record.token} {record.description[: candidate_rows.DESCRIPTION_MAX]}",
        "brew_installs": record.installs,
        "description": record.description or "?",
        "packaged_in": [f"brew {record.kind}"],
        "rrf": ranking.rrf(rank),
    }


def _formulas_of(candidates: list[Candidate], built: dict[str, list[str]]) -> dict[str, Candidate]:
    """Formula name (lower case) → the first repository row that installs with it: by the
    Homebrew package it has, or by a confirmed package that formulas are built from (`built`:
    `npm:likec4` → formula names, most installed first). Such a row without a Homebrew package
    gets the most installed one."""
    owners: dict[str, Candidate] = {}
    for row in candidates:
        found = row.get("packages")
        if not candidate_rows.is_repo(row["name"]) or not found:
            continue
        names = [str(p["name"]) for p in found if p["manager"] == "brew" and p["confirmed_by"]]
        keys = [
            f"{p['manager']}:{ownership.normal(p['manager'], p['name'])}"
            for p in found
            if p["confirmed_by"] and p["manager"] in BUILT_FROM
        ]
        formulas = next((built[key] for key in keys if key in built), [])
        if formulas and not any(p["manager"] in ownership.HOMEBREW for p in found):
            brew: Package = {"manager": "brew", "name": formulas[0], "confirmed_by": "homebrew"}
            row["packages"] = ownership.in_order([brew, *found], row["name"])
        for name in [*names, *formulas]:
            owners.setdefault(name.lower(), row)
    return owners


def _npm_pages(candidates: list[Candidate]) -> dict[str, Candidate]:
    """Address of an npm package page → the first repository row with that confirmed package."""
    pages: dict[str, Candidate] = {}
    for row in candidates:
        for package in row.get("packages") or [] if candidate_rows.is_repo(row["name"]) else []:
            if package["manager"] == "npm" and package["confirmed_by"]:
                pages.setdefault(f"{NPM}/{package['name']}", row)
    return pages


def one_row(candidates: list[Candidate], built: dict[str, list[str]]) -> list[Candidate]:
    """One row per tool: the row of a formula that a repository row installs with
    (`_formulas_of`) and the row of its confirmed npm package leave, and that row takes their
    facts (`_take_over`) and keeps its own place, also when the other row stood before it.
    Nothing else moves."""
    owners, pages, kept = _formulas_of(candidates, built), _npm_pages(candidates), []
    for row in candidates:
        url = row.get("url", "")
        owner = pages.get(url)
        if url == f"{BREW}/formula/{row['name']}":
            owner = owners.get(row["name"].lower())
        if owner is None:
            kept.append(row)
        else:
            _take_over(owner, row)
    return kept


def _take_over(owner: Candidate, row: Candidate) -> None:
    """Give the repository row the facts, texts and sources of the row that leaves."""
    facts: Candidate = row
    if row.get("url", "").startswith(BREW):  # the installs of the formula that is shown
        installs = owner.get("packages", [])
        shown = next(p["name"] for p in installs if p["manager"] in ownership.HOMEBREW)
        if row["name"].lower() != str(shown).lower():
            facts = {**row, "brew_installs": None}
    candidate_rows.merge_rows(owner, facts)


def advisory_note(candidate: Candidate) -> list[str]:
    """Return the warning about known vulnerabilities in the latest release, if there are any."""
    count = len(candidate.get("advisories") or [])
    plural = "y" if count == 1 else "ies"
    place = sanitize(candidate.get("advisories_of") or "the latest release").replace(",", " ")
    return [f"{count} known vulnerabilit{plural} in {place}"] if count else []


def package_note(candidate: Candidate) -> list[str]:
    """Return positive evidence for the quality notes: which package manager and how many
    installs ("brew formula: 72,620 installs/30 days"); empty if not packaged."""
    if not (packaged_in := candidate.get("packaged_in")):
        return []
    installs = candidate.get("brew_installs")
    count = f": {installs:,} installs/30 days" if installs else ""
    return [f"{', '.join(packaged_in)}{count}"]
