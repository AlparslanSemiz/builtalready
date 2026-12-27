"""Records of package registries as candidate rows (pure): npm, crates.io and ecosyste.ms."""

import re
from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import REPO_NAME, RepoResolver, empty_candidate
from builtalready.core.texts.readme_text import readme_intro
from builtalready.core.wording import counted

CUT_LINK = re.compile(
    r"(?:\s*!?\[)+[^\[\]]*(?:\][^\[\]]*)?$"
)  # npm cuts the text, maybe inside a link
LICENSE_MAX = 60  # characters of a license text


def package_candidate(
    name: str, description: str | None, repo: str | None, record_downloads: tuple[str, int | None]
) -> Candidate:
    """Build a candidate from a package record: named by `repo` (a resolved GitHub `owner/name`)
    if there is one, so it merges with other sources, else by package name and registry page.
    `record_downloads` is (registry page, monthly downloads)."""
    registry_page, monthly_downloads = record_downloads
    if description and "](" in description:  # npm takes the top of the README, often only badges
        description = CUT_LINK.sub("", readme_intro(description)).strip()
    row = empty_candidate(name, registry_page)
    if repo and REPO_NAME.fullmatch(repo):
        row = empty_candidate(repo, f"https://github.com/{repo}")
        row["package"] = (name, None)  # whose downloads these are: anybody can name a repository
    return {
        **row,
        "text": f"{name} {description or ''}",
        "monthly_downloads": monthly_downloads,
        "description": description or "?",
    }


def npm_candidate(npm_object: dict[str, Any], repo_parse: RepoResolver) -> Candidate:
    """Build a candidate from an npm search object (monthly downloads in `downloads.monthly`).
    `repo_parse` resolves the repository address; the real host check is in the I/O layer
    (`github_urls.github_repo`)."""
    package = npm_object["package"]
    registry_page = f"https://www.npmjs.com/package/{package['name']}"
    repo = repo_parse((package.get("links") or {}).get("repository"))
    monthly = (npm_object.get("downloads") or {}).get("monthly")
    candidate = package_candidate(
        package["name"], package.get("description"), repo, (registry_page, monthly)
    )
    return {**candidate, "ecosystem": "npm"}


def crate_candidate(crate: dict[str, Any], repo_parse: RepoResolver) -> Candidate:
    """Build a candidate from a crates.io search object (a third of the last 90 days' downloads)."""
    registry_page = f"https://crates.io/crates/{crate['name']}"
    monthly = (crate.get("recent_downloads") or 0) // 3
    repo = repo_parse(crate.get("repository"))
    candidate = package_candidate(
        crate["name"], crate.get("description"), repo, (registry_page, monthly)
    )
    return {**candidate, "ecosystem": "cargo"}


def _top(packages: list[dict[str, Any]], field: str) -> int | None:
    """Return the largest count, or None if no package gives one (Go binaries report none)."""
    counts = [package[field] for package in packages if isinstance(package.get(field), int)]
    return max(counts) if counts else None


def usage_text(monthly: int | None, dependents: int | None, total: int | None = None) -> str:
    """The usage cell: downloads (of a month if known, else in total) and dependents; what is not
    known is left out."""
    if monthly is None and dependents is None and total is None:
        return "?"
    parts = []
    if monthly is not None:
        parts.append(f"{monthly:,}/month")
    elif total is not None:
        parts.append(f"{total:,} downloads in total")
    if dependents is not None:
        parts.append(counted(dependents, "dependent"))
    return " · ".join(parts)


# the words of a license name that its SPDX id leaves out ("The Apache License, Version 2.0")
GENERAL_WORDS = frozenset(
    {"the", "license", "licence", "licensed", "under", "version", "v", "software", "and", "or",
     "later", "only", "new", "revised", "simplified", "modified", "clause", "public", "general",
     "gnu", "foundation", "inc"}
)  # fmt: skip
FULL_NAMES = {"mpl": "mozilla", "epl": "eclipse", "agpl": "affero", "lgpl": "lesser",
              "isc": "internet systems consortium", "unlicense": "unlicensed"}  # fmt: skip


CUSTOM = "custom license"
# the start of an SPDX id or of a known name; a sentence with another start is no license name
PLAUSIBLE = re.compile(
    r"(?i)\(?(?:the\s+)?(?:new\s+|modified\s+|simplified\s+|gnu\s+|creative\s+commons\b|mozilla\s+"
    r"|eclipse\s+|academic\s+|python\s+|[23]-clause\s+|public\s+domain\b|other\b|unknown\b"
    r"|proprietary\b|(?:0?bsd|mit|x11|apache|asl|a?gpl|lgpl|mpl|isc|epl|eupl|cddl|cc0?|unlicense|zlib"
    r"|wtfpl|psf|zpl|boost|bsl|busl|artistic|ofl|ms-|postgresql|openssl|fsl|elastic|sspl|ncsa)"
    r"(?![a-z]))|^[\w.+-]+$"
)
AS_STATED = re.compile(r"\b(?:AND|WITH)\b")  # SPDX operators
CHOICE = re.compile(r"(?i)\bor\b|/")  # "MIT/Apache-2.0" is the old form of crates.io


def is_license_name(text: str) -> bool:
    """May this be the name of a license, and not a sentence of a stranger?"""
    return bool(PLAUSIBLE.match(text))


def _license_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", re.sub(r"v?\d", " ", text.casefold())))  # "GPLv3": gpl


def stated_license(record: dict[str, Any]) -> str:
    """The license of a package record. ecosyste.ms also gives a guessed SPDX id; it counts only if
    it covers every word of the stated text: it makes "BSD, CC BY-NC-SA" (not for commercial use)
    a BSD-3-Clause and "FSL-1.1-ALv2" (not open source) a CERN-OHL-W-2.0."""
    raw = " ".join(str(record.get("licenses") or "").split())[:LICENSE_MAX]
    if raw and not is_license_name(raw):  # a stranger's free text: "SEE LICENSE IN README.md"
        return CUSTOM
    if AS_STATED.search(raw):  # "MIT AND OFL-1.1": both hold, and a list would hide that
        return raw
    # without a word between them nobody said that you may choose
    link = " OR " if CHOICE.search(raw) else ", "
    guessed = link.join(map(str, record.get("normalized_licenses") or []))
    if raw.casefold() in {"", "other"}:
        return guessed
    known = _license_words(guessed)
    known |= {word for id_, name in FULL_NAMES.items() if id_ in known for word in name.split()}
    return guessed if guessed and _license_words(raw) <= known | GENERAL_WORDS else raw


def package_summary(packages: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize ecosyste.ms package records (one repository, one ecosystem): last release date,
    most downloads and dependent repositories (NuGet: packages), the most downloaded package with
    its version, and the record's license (`package_license`, for display only). crates.io counts
    downloads in total, not per month (`total_downloads`). Empty input gives an empty dict."""
    if not packages:
        return {}
    # without a version the date is the one of the last look, not of a release
    dates = [
        package.get("latest_release_published_at")
        for package in packages
        if package.get("latest_release_number") or "latest_release_number" not in package
    ]
    download = _top(packages, "downloads")
    # hardly any repository counts for NuGet (QRCoder: 10 repositories, 698 packages)
    is_nuget = packages[0].get("ecosystem") == "nuget"
    dependents = _top(packages, "dependent_packages_count" if is_nuget else "dependent_repos_count")
    license_ = stated_license(packages[0])
    in_total = packages[0].get("downloads_period") == "total"
    return {
        "last_release": releases.later(*dates),
        "total_downloads" if in_total else "monthly_downloads": download,
        "dependents": dependents,
        "package": (packages[0].get("name"), packages[0].get("latest_release_number")),
    } | ({"package_license": license_} if license_ else {})
