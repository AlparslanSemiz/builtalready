"""Records of package registries as candidate rows (pure): npm, crates.io and ecosyste.ms."""

from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import REPO_NAME, RepoResolver, empty_candidate
from builtalready.core.wording import counted


def package_candidate(
    name: str, description: str | None, repo: str | None, record_downloads: tuple[str, int | None]
) -> Candidate:
    """Build a candidate from a package record: named by `repo` (a resolved GitHub `owner/name`)
    if there is one, so it merges with other sources, else by package name and registry page.
    `record_downloads` is (registry page, monthly downloads)."""
    registry_page, monthly_downloads = record_downloads
    row_name, link = name, registry_page
    if repo and REPO_NAME.fullmatch(repo):
        row_name, link = repo, f"https://github.com/{repo}"
    return {
        **empty_candidate(row_name, link),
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
    """The usage cell: downloads (of a month if known, else in total) and dependents."""
    if monthly is None and dependents is None and total is None:
        return "?"
    months = "?/month" if monthly is None else f"{monthly:,}/month"
    downloads = f"{total:,} in total" if monthly is None and total is not None else months
    used = "? dependents" if dependents is None else counted(dependents, "dependent")
    return f"{downloads} · {used}"


def package_summary(packages: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize ecosyste.ms package records (one repository, one ecosystem): last release date,
    most downloads and dependent repositories, the most downloaded package with its version, and
    the record's license (`package_license`, for display only). crates.io counts downloads in
    total, not per month (`total_downloads`). Empty input gives an empty dict."""
    if not packages:
        return {}
    dates = [package.get("latest_release_published_at") for package in packages]
    download, dependents = _top(packages, "downloads"), _top(packages, "dependent_repos_count")
    licenses = packages[0].get("normalized_licenses") or []
    in_total = packages[0].get("downloads_period") == "total"
    return {
        "last_release": releases.later(*dates),
        "total_downloads" if in_total else "monthly_downloads": download,
        "dependents": dependents,
        "package": (packages[0].get("name"), packages[0].get("latest_release_number")),
    } | ({"package_license": " OR ".join(map(str, licenses))} if licenses else {})
