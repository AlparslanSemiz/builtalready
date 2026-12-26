"""Pure parsing for need texts: recipes written by others (tldr descriptions and example lines,
long Debian package descriptions; awesome parts come from the hub index in
`builders/needs_builder.py`).

Input is downloaded, untrusted data: parsed only as text, repository names checked with
`REPO_NAME`. Matching uses the `github.com/owner/name` link, not the name; without a link in tldr,
only an unambiguous Debian binary or Homebrew formula name is used. Fusion is in `ranking.fuse`."""

import re
from collections.abc import Iterator, Sequence

from builtalready.core.candidate_rows import REPO_NAME
from builtalready.core.texts import github_urls

ADDRESS_SPLIT = re.compile(r"[\s<>()\[\]\"']+")  # splits address parts (linear split; no ReDoS)
FAKE = frozenset({"sponsors", "orgs", "topics", "features", "marketplace", "apps", "about"})
TLDR_PATH = re.compile(r"pages\.en/[a-z0-9_-]+/([A-Za-z0-9_+.-]+)\.md")
CHUNK_MAX = 2000  # characters per recipe part; the total per repository is capped by the builder


def github_name(url: object) -> str | None:
    """Return the first GitHub repository address in the text (real host check:
    `github_urls.github_repo`) as lower-case "owner/name"; None if there is none, it is one of
    GitHub's own pages or it is invalid."""
    chunks = ADDRESS_SPLIT.split(url) if isinstance(url, str) else []
    for chunk in (part for part in chunks if "github.com" in part.lower()):
        name = (github_urls.github_repo(chunk) or "").lower()
        if name and name.split("/")[0] not in FAKE and REPO_NAME.fullmatch(name):
            return name
    return None


def paragraphs(text: str) -> Iterator[dict[str, str]]:
    """Yield the paragraphs of a Debian control file as {field: value}; continuation lines are
    joined with newlines."""
    for block in text.split("\n\n"):
        field, lines_by_field = "", {}  # field → lines; joined at the end (linear)
        for row in block.splitlines():
            if row[:1] in {" ", "\t"} and field:
                lines_by_field[field].append(row[1:])
            elif ":" in row:
                field, _, value = row.partition(":")
                lines_by_field[field] = [value.strip()]
        if lines_by_field:
            yield {name: "\n".join(lines) for name, lines in lines_by_field.items()}


def pair_repos(sources: str) -> dict[str, str]:
    """Map Debian `Sources` binary package names to GitHub repositories (from Homepage or Vcs
    fields only). A binary that maps to more than one repository is ambiguous and dropped."""
    mapping: dict[str, str | None] = {}
    for paragraph in paragraphs(sources):
        addresses = (
            paragraph.get("Homepage"),
            paragraph.get("Vcs-Git"),
            paragraph.get("Vcs-Browser"),
        )
        repo = next((found for found in map(github_name, addresses) if found), None)
        binaries = [name.strip() for name in paragraph.get("Binary", "").split(",")]
        for binary in filter(None, binaries):
            mapping[binary] = repo if mapping.get(binary, repo) == repo else None
    return {name: found for name, found in mapping.items() if found}


def debian_recipes(translation: str, binary_repos: dict[str, str]) -> Iterator[tuple[str, str]]:
    """Yield (repository, long description) from Debian `Translation-en`, only for binaries mapped
    to a repository."""
    for paragraph in paragraphs(translation):
        repo = binary_repos.get(paragraph.get("Package", ""))
        description = paragraph.get("Description-en", "")
        if repo and description:
            yield repo, description.replace("\n.", "")[:CHUNK_MAX]


def tldr_page(text: str) -> tuple[str | None, str]:
    """Read a tldr page: (repository in the "More information" link, description and example
    lines)."""
    repo, lines = None, []
    for row in text.splitlines():
        stripped = row.strip()
        if stripped.startswith("> More information:"):
            repo = github_name(stripped)
        elif stripped.startswith(("> ", "- ")):
            lines.append(stripped[2:].rstrip(":"))
    return repo, "\n".join(lines)[:CHUNK_MAX]


def tldr_repo(command: str, link: str | None, name_maps: Sequence[dict[str, str]]) -> str | None:
    """Return the page's repository: the GitHub link if any; else the one repository the command
    name maps to in the name maps (Debian binaries, Homebrew formulas); else None (no guessing by
    name)."""
    if link:
        return link
    repos = {repo for mapping in name_maps if (repo := mapping.get(command))}
    return repos.pop() if len(repos) == 1 else None
