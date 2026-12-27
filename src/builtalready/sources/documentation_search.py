"""The page of a project's own documentation that names what a condition asks for (deep search).

A README often leaves a detail to a page deep in `docs/` ("Only OIDC compliant OAuth providers are
supported", karakeep). GitHub's code search finds that page by the name in the condition: "OIDC",
"PostgreSQL". Only names are looked up, and only if the README does not have them: a common word
such as "import" is on every page, and GitHub allows ten such searches a minute."""

import functools
import re
import urllib.parse
from collections.abc import Sequence

from builtalready.core.candidate_rows import is_repo
from builtalready.infra import concurrency, errors
from builtalready.infra.net import read_json
from builtalready.sources import remote_search

SEARCHES = 6  # at most, per deep search
PAGE_MAX = 200_000  # characters of one page
CAPITALS = re.compile(r"[A-Z0-9].*[A-Z]|[A-Z].*[0-9]")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9.+#-]*[A-Za-z0-9+#]")
PAGES = "extension:md extension:rst extension:mdx extension:adoc"  # any of them
FOLDER = re.compile(r"(?i)^(?:[^/]+/){0,2}(?:docs?|documentation|website|wiki|manual)/")
OLD = re.compile(r"(?i)version|release|changelog|news|blog|/i18n/|translat")


def names_in(condition: str) -> list[str]:
    """The names in a condition: words with two capitals or a digit ("PostgreSQL", "S3"), and
    capitalised words after the first one ("alerts to Matrix")."""
    words = WORD.findall(condition)
    return [
        word
        for place, word in enumerate(words)
        if CAPITALS.search(word) or (place and word[0].isupper())
    ]


def add(texts: dict[str, str], readmes: dict[str, str], conditions: Sequence[str]) -> None:
    """Append to `texts` (documentation by repository) the page that names a condition which the
    README does not, for the first repositories (at most `SEARCHES` searches)."""
    names = list(dict.fromkeys(name for text in conditions for name in names_in(text)))
    wanted = [
        (repo, name)
        for repo, readme in readmes.items()
        for name in names
        if is_repo(repo) and name.lower() not in f"{readme} {texts.get(repo, '')}".lower()
    ][:SEARCHES]
    reads = [functools.partial(_page, repo, name) for repo, name in wanted]
    for (repo, _), read in zip(wanted, concurrency.run_concurrently(reads), strict=True):
        if text := read.result():
            texts[repo] = f"{texts.get(repo, '')}\n\n{text}".strip()


def _page(repo: str, name: str) -> str:
    """The best documentation page of the repository with this name in it; empty if there is none
    or GitHub did not answer (the condition then stays unproven)."""
    query = {"q": f'repo:{repo} "{name}" {PAGES}', "per_page": 20}
    try:
        found = read_json(remote_search.read_github("search/code", query))["items"]
        paths = [str(entry["path"]) for entry in found]
        path = next((p for p in paths if FOLDER.search(p) and not OLD.search(p)), None)
        if path is None:
            return ""
        address = f"repos/{repo}/contents/{urllib.parse.quote(path)}"
        return remote_search.read_github(address, raw=True)[:PAGE_MAX]
    except (*errors.ERRORS, LookupError, TypeError):
        return ""
